"""
Vision Tool for Monday Agent

An optional tool that provides direct image understanding capabilities
using OpenAI Vision API. This can be used as a fallback or complement
to xAI's native image understanding.

Usage:
    Add to agent tools: Agent(tools=[VisionTool(), ...])
    
    Agent can then call: analyze_image(image_url="...", question="What's in this image?")
"""

import os
from typing import Optional

try:
    import openai
    OPENAI_AVAILABLE = True
except ImportError:
    OPENAI_AVAILABLE = False


def analyze_image(
    image_url: str,
    question: str = "Describe this image in detail.",
    model: str = "gpt-4o-mini"
) -> str:
    """
    Analyze an image using OpenAI's Vision API.
    
    Args:
        image_url: URL of the image to analyze
        question: Question or instruction about the image
        model: OpenAI model to use (default: gpt-4o-mini for cost efficiency)
    
    Returns:
        Text description/analysis of the image
    """
    if not OPENAI_AVAILABLE:
        return "Error: openai package not installed. Run: pip install openai"
    
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        return "Error: OPENAI_API_KEY environment variable not set"
    
    try:
        client = openai.OpenAI(api_key=api_key)
        
        response = client.chat.completions.create(
            model=model,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": question},
                        {
                            "type": "image_url",
                            "image_url": {"url": image_url}
                        }
                    ]
                }
            ],
            max_tokens=1000
        )
        
        return response.choices[0].message.content
        
    except Exception as e:
        return f"Error analyzing image: {str(e)}"


def analyze_image_base64(
    image_base64: str,
    media_type: str = "image/jpeg",
    question: str = "Describe this image in detail.",
    model: str = "gpt-4o-mini"
) -> str:
    """
    Analyze an image from base64 encoded data.
    
    Args:
        image_base64: Base64 encoded image data
        media_type: MIME type (image/jpeg, image/png, image/gif, image/webp)
        question: Question or instruction about the image
        model: OpenAI model to use
    
    Returns:
        Text description/analysis of the image
    """
    if not OPENAI_AVAILABLE:
        return "Error: openai package not installed"
    
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        return "Error: OPENAI_API_KEY not set"
    
    try:
        client = openai.OpenAI(api_key=api_key)
        
        # Construct data URL
        data_url = f"data:{media_type};base64,{image_base64}"
        
        response = client.chat.completions.create(
            model=model,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": question},
                        {
                            "type": "image_url",
                            "image_url": {"url": data_url}
                        }
                    ]
                }
            ],
            max_tokens=1000
        )
        
        return response.choices[0].message.content
        
    except Exception as e:
        return f"Error analyzing image: {str(e)}"


# Export functions that can be added as Agno tools
__all__ = ["analyze_image", "analyze_image_base64"]
