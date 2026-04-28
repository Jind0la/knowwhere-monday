"""
Tests for Multimodal Support

Run with: cd AgnoAgent && python -m pytest test_multimodal.py -v
"""

import pytest
from unittest.mock import Mock, patch


class TestImageObjectCreation:
    """Test Agno Image object creation."""
    
    def test_image_from_url(self):
        """Test creating Image object from URL."""
        try:
            from agno.media import Image
            img = Image(url="https://example.com/test.jpg")
            assert img.url == "https://example.com/test.jpg"
        except ImportError:
            pytest.skip("agno.media not available")
    
    def test_image_from_bytes(self):
        """Test creating Image object from bytes."""
        try:
            from agno.media import Image
            fake_bytes = b"\\x89PNG\\r\\n\\x1a\\n" + b"\\x00" * 100
            img = Image(content=fake_bytes)
            assert img.content is not None
            assert len(img.content) > 0
        except ImportError:
            pytest.skip("agno.media not available")


class TestVisionTool:
    """Test Vision Tool functions."""
    
    def test_analyze_image_missing_api_key(self):
        """Test that missing API key returns error."""
        from vision_tool import analyze_image
        
        with patch.dict('os.environ', {'OPENAI_API_KEY': ''}):
            result = analyze_image("https://example.com/img.jpg")
            assert "Error" in result or "OPENAI_API_KEY" in result
    
    def test_analyze_image_function_exists(self):
        """Test that analyze_image function is importable."""
        from vision_tool import analyze_image, analyze_image_base64
        assert callable(analyze_image)
        assert callable(analyze_image_base64)


class TestNativeGrokMultimodal:
    """Test NativeGrok multimodal extensions."""
    
    def test_process_images_for_context(self):
        """Test that image context processing works."""
        try:
            from native_grok import NativeGrok
            from agno.media import Image
            
            grok = NativeGrok(id="grok-4-1-fast")
            
            # Test with URL
            images = [Image(url="https://example.com/test.jpg")]
            context = grok._process_images_for_context(images)
            assert "Image 1" in context
            assert "URL" in context
            
        except ImportError:
            pytest.skip("Required modules not available")
    
    def test_empty_images_returns_empty(self):
        """Test that empty images list returns empty string."""
        try:
            from native_grok import NativeGrok
            
            grok = NativeGrok(id="grok-4-1-fast")
            context = grok._process_images_for_context([])
            assert context == ""
            
        except ImportError:
            pytest.skip("Required modules not available")


class TestMultimodalEndpoint:
    """Test API endpoint (requires running server)."""
    
    @pytest.mark.skip(reason="Requires running server")
    def test_multimodal_endpoint_exists(self):
        """Test that multimodal endpoint responds."""
        import httpx
        response = httpx.get("http://localhost:8000/api/health")
        assert response.status_code == 200
        data = response.json()
        assert data.get("multimodal") == True


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
