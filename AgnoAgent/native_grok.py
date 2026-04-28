
from typing import Optional, List, Any, Dict, Iterator
from dataclasses import dataclass, field
import asyncio
import base64

from agno.models.base import Model
from agno.models.message import Message
from agno.models.response import ModelResponse
from agno.utils.log import logger

# Import Agno media types for multimodal support
try:
    from agno.media import Image, Audio, Video
    AGNO_MEDIA_AVAILABLE = True
except ImportError:
    AGNO_MEDIA_AVAILABLE = False
    Image = Audio = Video = None

try:
    from xai_sdk import Client
    from xai_sdk.chat import user, system, assistant, tool_result
    from xai_sdk.tools import web_search, x_search
    XAI_SDK_AVAILABLE = True
except ImportError:
    XAI_SDK_AVAILABLE = False

@dataclass
class NativeGrok(Model):
    id: str = "grok-4-1-fast"
    name: str = "NativeGrok"
    provider: str = "xAI"
    
    # Native tool flags & params
    enable_web_search: bool = True
    web_search_params: Dict[str, Any] = field(default_factory=dict)
    
    enable_x_search: bool = True
    x_search_params: Dict[str, Any] = field(default_factory=dict)
    
    # Internal client
    _client: Optional[Any] = field(default=None, repr=False)

    def __post_init__(self):
        super().__post_init__()
        if not XAI_SDK_AVAILABLE:
            logger.error("xai-sdk not installed. specific features will fail.")

    def get_client(self) -> Any:
        if self._client:
            return self._client
        import os
        return Client(api_key=os.getenv("XAI_API_KEY"))

    def _convert_messages(self, messages: List[Message], chat: Any, images: List[Any] = None):
        """Helper to convert Agno messages to xAI SDK chat items.
        
        Args:
            messages: List of Agno Message objects
            chat: xAI SDK chat session
            images: Optional list of Image objects to attach to last user message
        
        Note: Grok 4.1 supports native multimodal via content blocks.
        When images are provided, user messages use the format:
        [{"type": "text", "text": "..."}, {"type": "image_url", "image_url": {"url": "..."}}]
        """
        from xai_sdk.chat import chat_pb2
        
        for idx, m in enumerate(messages):
            logger.debug(f"[NativeGrok] Converting message: role={m.role}, content_preview={str(m.content)[:100]}...")
            
            # Check for images: first from kwarg (for last message), then from Message.images attribute
            msg_images = getattr(m, 'images', None) or []
            is_last_user = (m.role == "user" and idx == len(messages) - 1)
            
            # Combine images from kwarg (if last user message) and from message attribute
            all_images = list(msg_images)
            if is_last_user and images:
                all_images.extend(images)
            
            attach_images = m.role == "user" and len(all_images) > 0
            
            if m.role == "system":
                chat.append(system(m.content))
            elif m.role == "user":
                if attach_images:
                    # Grok 4.1 native multimodal: use content blocks (protobuf)
                    logger.info(f"[NativeGrok] Native multimodal: attaching {len(all_images)} images to user message")
                    try:
                        multimodal_blocks = self._build_multimodal_content(m.content, all_images)
                        # We create a user message with content blocks manually if user() helper fails
                        user_msg = user("")
                        user_msg.content.clear()
                        user_msg.content.extend(multimodal_blocks)
                        chat.append(user_msg)
                        logger.debug(f"[NativeGrok] Successfully sent protobuf content blocks")
                    except Exception as e:
                        # Fallback: Something went wrong with protobuf construction
                        logger.warning(f"[NativeGrok] Protobuf content blocks failed, using text fallback: {e}")
                        image_context = self._process_images_as_text(all_images)
                        enhanced_content = f"{m.content}\n\n[Image Context]\n{image_context}"
                        chat.append(user(enhanced_content))
                else:
                    chat.append(user(m.content))
            elif m.role == "assistant":
                # Ensure content is string (xAI fails on None)
                content_str = m.content if m.content is not None else ""
                msg = assistant(content_str)
                
                if hasattr(m, "tool_calls") and m.tool_calls:
                      import json
                      
                      for tc in m.tool_calls:
                          fn_name = ""
                          fn_args = ""
                          tc_id = ""

                          if isinstance(tc, dict):
                              fn_name = tc.get("function", {}).get("name", "") or tc.get("name", "")
                              args_val = tc.get("function", {}).get("arguments", "") or tc.get("arguments", "")
                              fn_args = json.dumps(args_val) if isinstance(args_val, dict) else str(args_val)
                              tc_id = tc.get("id", "")
                          else:
                              fn_name = getattr(tc, "function", {}).name if hasattr(tc, "function") else getattr(tc, "name", "")
                              fn_args = getattr(tc, "function", {}).arguments if hasattr(tc, "function") else getattr(tc, "arguments", "")
                              tc_id = getattr(tc, "id", "")

                          pb_tc = chat_pb2.ToolCall(
                              id=tc_id,
                              function=chat_pb2.FunctionCall(
                                  name=fn_name,
                                  arguments=fn_args
                              )
                          )
                          msg.tool_calls.append(pb_tc)

                chat.append(msg)
            elif m.role == "tool":
                msg = tool_result(result=m.content)
                chat.append(msg)
            else:
                chat.append(user(m.content))

    def _build_multimodal_content(self, text: str, images: List[Any]) -> list:
        """Build native multimodal content blocks using xAI SDK protobuf types."""
        from xai_sdk.chat import chat_pb2
        content_blocks = []
        
        # Add text block first
        if text:
            content_blocks.append(chat_pb2.Content(text=text))
        
        # Add image blocks
        for i, img in enumerate(images):
            image_block = self._image_to_content_block(img, i)
            if image_block:
                content_blocks.append(image_block)
        
        logger.debug(f"[NativeGrok] Built {len(content_blocks)} protobuf content blocks")
        return content_blocks
    
    def _image_to_content_block(self, img: Any, index: int = 0) -> Optional[Any]:
        """Convert a single Image object to a chat_pb2.Content(image_url=...) block."""
        from xai_sdk.chat import chat_pb2
        
        url = None
        
        if hasattr(img, 'url') and img.url:
            logger.debug(f"[NativeGrok] Image {index+1}: using URL")
            url = img.url
        
        elif hasattr(img, 'content') and img.content:
            if isinstance(img.content, bytes):
                image_bytes = img.content
                media_type = self._detect_image_type(image_bytes)
                
                # Always compress for xAI API (4MB gRPC limit, base64 adds ~33%)
                MAX_SIZE_BYTES = 1500 * 1024  # 1.5MB target
                image_bytes, media_type = self._compress_image(image_bytes, MAX_SIZE_BYTES)
                
                b64_data = base64.b64encode(image_bytes).decode('utf-8')
                url = f"data:{media_type};base64,{b64_data}"
                logger.debug(f"[NativeGrok] Image {index+1}: encoded as base64 ({len(image_bytes)} bytes)")
        
        elif hasattr(img, 'filepath') and img.filepath:
            try:
                with open(img.filepath, 'rb') as f:
                    file_bytes = f.read()
                
                media_type = self._detect_image_type(file_bytes)
                
                # Compress if too large
                MAX_SIZE_BYTES = 2 * 1024 * 1024
                if len(file_bytes) > MAX_SIZE_BYTES:
                    file_bytes, media_type = self._compress_image(file_bytes, MAX_SIZE_BYTES)
                
                b64_data = base64.b64encode(file_bytes).decode('utf-8')
                url = f"data:{media_type};base64,{b64_data}"
                logger.debug(f"[NativeGrok] Image {index+1}: read from file {img.filepath}")
            except Exception as e:
                logger.warning(f"[NativeGrok] Failed to read image file {img.filepath}: {e}")
        
        if url:
            # Protocol fix: image_url field in Content is a message with an image_url string field.
            content = chat_pb2.Content()
            content.image_url.image_url = url
            return content
        
        logger.warning(f"[NativeGrok] Image {index+1}: no valid source found")
        return None
    
    def _compress_image(self, image_bytes: bytes, max_size: int) -> tuple:
        """Compress image to fit within size limit. Returns (bytes, mime_type)."""
        try:
            from PIL import Image as PILImage
            from io import BytesIO
            
            img = PILImage.open(BytesIO(image_bytes))
            
            # Convert to RGB if necessary (for JPEG)
            if img.mode in ('RGBA', 'P'):
                img = img.convert('RGB')
            
            # Resize if too large for better compression
            MAX_DIMENSION = 800
            if max(img.size) > MAX_DIMENSION:
                img.thumbnail((MAX_DIMENSION, MAX_DIMENSION), PILImage.Resampling.LANCZOS)
                logger.debug(f"[NativeGrok] Resized image to {img.size}")
            
            # Compress with decreasing quality
            for quality in [85, 70, 55, 40, 25]:
                output = BytesIO()
                img.save(output, format='JPEG', quality=quality, optimize=True)
                compressed = output.getvalue()
                if len(compressed) <= max_size:
                    logger.debug(f"[NativeGrok] Compressed image to {len(compressed)} bytes (quality={quality})")
                    return compressed, "image/jpeg"
            
            # Last resort
            output = BytesIO()
            img.save(output, format='JPEG', quality=20, optimize=True)
            return output.getvalue(), "image/jpeg"
            
        except Exception as e:
            logger.warning(f"[NativeGrok] Image compression failed: {e}")
            return image_bytes, self._detect_image_type(image_bytes)

    
    def _detect_image_type(self, data: bytes) -> str:
        """Detect image MIME type from magic bytes."""
        if data[:8] == b'\x89PNG\r\n\x1a\n':
            return "image/png"
        if data[:2] == b'\xff\xd8':
            return "image/jpeg"
        if data[:6] in (b'GIF87a', b'GIF89a'):
            return "image/gif"
        if data[:4] == b'RIFF' and data[8:12] == b'WEBP':
            return "image/webp"
        return "image/jpeg"  # Default fallback
    
    def _process_images_as_text(self, images: List[Any]) -> str:
        """Fallback: Process Image objects as text context (for SDKs without native support)."""
        if not images:
            return ""
        
        context_parts = []
        for i, img in enumerate(images):
            if hasattr(img, 'url') and img.url:
                context_parts.append(f"Image {i+1}: {img.url}")
            elif hasattr(img, 'content') and img.content:
                context_parts.append(f"Image {i+1}: [Binary data, {len(img.content)} bytes]")
            elif hasattr(img, 'filepath') and img.filepath:
                context_parts.append(f"Image {i+1}: File at {img.filepath}")
        
        return "\n".join(context_parts) if context_parts else "[No images]"
    
    # Keep old method name for backwards compatibility
    def _process_images_for_context(self, images: List[Any]) -> str:
        """Deprecated: Use _process_images_as_text or _build_multimodal_content instead."""
        return self._process_images_as_text(images)


    def _get_sdk_tools(self, **kwargs) -> tuple[List[Any], List[str]]:
        """Helper to prepare xAI SDK tools and identify allowed tool names for Agno."""
        from xai_sdk.tools import web_search, x_search
        import json
        from xai_sdk.chat import chat_pb2
        
        allowed_tool_names = []
        
        sdk_tools = []
        if self.enable_web_search:
            # Add native xAI web search tool
            sdk_tools.append(web_search(**self.web_search_params))
            allowed_tool_names.append("web_search")
            
        if self.enable_x_search:
            # Add native xAI X search tool
            sdk_tools.append(x_search(**self.x_search_params))
            allowed_tool_names.append("x_search")

        # Add additional tools provided by the Agno agent
        extra_tools = kwargs.get('tools', [])
        logger.debug(f"[NativeGrok] Raw extra_tools count: {len(extra_tools)}")
        if extra_tools:
            for t in extra_tools:
                name = ""
                if hasattr(t, "name"):
                    name = t.name
                elif isinstance(t, dict):
                    name = t.get("function", {}).get("name") or t.get("name")
                
                if not name:
                    logger.debug(f"[NativeGrok] Skipping tool without name: {t}")
                    continue

                # CRITICAL: If the name matches a native xAI tool we already added,
                # we do NOT add it to sdk_tools to avoid "Duplicate tool names" crash.
                # However, we DO add it to allowed_tool_names so Agno recognizes the response.
                if name in ["web_search", "x_search"]:
                    if name not in allowed_tool_names:
                        allowed_tool_names.append(name)
                    logger.debug(f"[NativeGrok] Skipping shadow tool {name} (native xAI version used instead)")
                else:
                    # Convert to xAI pb_tool
                    parameters = getattr(t, "parameters", {}) if hasattr(t, "parameters") else t.get("function", {}).get("parameters", {}) if isinstance(t, dict) else {}
                    description = getattr(t, "description", "") if hasattr(t, "description") else t.get("function", {}).get("description", "") if isinstance(t, dict) else ""
                    
                    parameters_json = json.dumps(parameters) if parameters else "{}"
                    
                    pb_tool = chat_pb2.Tool(
                        function=chat_pb2.Function(
                            name=name,
                            description=description,
                            parameters=parameters_json
                        )
                    )
                    sdk_tools.append(pb_tool)
                    allowed_tool_names.append(name)
                    logger.debug(f"[NativeGrok] Added Agno tool: {name}")
        
        logger.info(f"[NativeGrok] Final Allowed Agno tools: {allowed_tool_names}")
        return sdk_tools, allowed_tool_names

    def invoke(self, messages: List[Message], **kwargs) -> ModelResponse:
        """
        Synchronous invocation of the xAI SDK.
        Supports multimodal via images kwarg.
        """
        client = self.get_client()
        sdk_tools, allowed_tool_names = self._get_sdk_tools(**kwargs)
        
        # Extract multimodal parameters
        images = kwargs.get('images', None)
        if images:
            logger.info(f"[NativeGrok] Multimodal invoke with {len(images)} images")

        # Create Chat session
        chat = client.chat.create(
            model=self.id,
            tools=sdk_tools,
        )

        self._convert_messages(messages, chat, images=images)

        final_content = ""
        tool_calls = []
        
        try:
            for response, chunk in chat.stream():
                if chunk.content:
                    final_content += chunk.content
                if chunk.tool_calls:
                     for tc in chunk.tool_calls:
                        if tc.function.name in allowed_tool_names:
                            tc_dict = {
                                "id": tc.id or f"call_{tc.function.name}",
                                "type": "function",
                                "function": {
                                    "name": tc.function.name,
                                    "arguments": tc.function.arguments or "{}"
                                }
                            }
                            logger.info(f"[NativeGrok] Yielding Tool Call (Sync): {tc_dict}")
                            tool_calls.append(tc_dict)

        except Exception as e:
            logger.error(f"Error during xAI generation: {e}")
            return ModelResponse(content=f"Error: {e}")

        return ModelResponse(
            content=final_content,
            role="assistant",
            tool_calls=tool_calls if tool_calls else None
        )

    def invoke_stream(self, messages: List[Message], **kwargs) -> Iterator[ModelResponse]:
        """
        Streaming invocation of the xAI SDK.
        Supports multimodal via images kwarg.
        """
        client = self.get_client()
        sdk_tools, allowed_tool_names = self._get_sdk_tools(**kwargs)
        
        # Extract multimodal parameters
        images = kwargs.get('images', None)
        if images:
            logger.info(f"[NativeGrok] Multimodal stream with {len(images)} images")

        # Create Chat session
        chat = client.chat.create(
            model=self.id,
            tools=sdk_tools,
        )

        self._convert_messages(messages, chat, images=images)

        try:
            for response, chunk in chat.stream():
                content_delta = chunk.content or ""
                
                tools_delta = []
                if chunk.tool_calls:
                    for tc in chunk.tool_calls:
                        if tc.function.name in allowed_tool_names:
                            # Use provided ID or generate a per-run unique one
                            import time
                            ts = int(time.time() * 1000) % 1000000
                            tc_id = tc.id or f"call_{tc.function.name}_{ts}"
                            
                            tc_dict = {
                                "id": tc_id,
                                "type": "function",
                                "function": {
                                    "name": tc.function.name,
                                    "arguments": tc.function.arguments or "{}"
                                }
                            }
                            logger.info(f"[NativeGrok] Yielding Tool Call (Stream): {tc_dict}")
                            tools_delta.append(tc_dict)

                yield ModelResponse(
                    content=content_delta,
                    role="assistant",
                    tool_calls=tools_delta if tools_delta else None
                )
        except Exception as e:
            yield ModelResponse(content=f"Error: {e}")

    async def ainvoke(self, messages: List[Message], **kwargs) -> ModelResponse:
        """Async invocation using asyncio.to_thread for blocking SDK calls."""
        # ignore kwargs
        return await asyncio.to_thread(self.invoke, messages, **kwargs)

    async def ainvoke_stream(self, messages: List[Message], **kwargs) -> Any:
        """Async streaming invocation."""
        iterator = await asyncio.to_thread(self.invoke_stream, messages, **kwargs)
        for item in iterator:
            yield item
            await asyncio.sleep(0)

    def _parse_provider_response(self, response: Any) -> ModelResponse:
        return response

    def _parse_provider_response_delta(self, response_delta: Any) -> ModelResponse:
        return response_delta
