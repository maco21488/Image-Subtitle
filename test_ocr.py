#!/usr/bin/env python3
import sys
import os
sys.path.append(os.path.dirname(__file__))

def test_comic_detector():
    try:
        # Test comic detector directly
        sys.path.append(r"d:\Python\Image Subtitle\comic-text-detector")
        from inference import TextDetector
        import cv2
        import urllib.request
        import os
        
        print("Downloading comic detector model...")
        model_dir = r"d:\Python\Image Subtitle\comic-text-detector\models"
        os.makedirs(model_dir, exist_ok=True)
        model_path = os.path.join(model_dir, "comictextdetector.pt")
        
        if not os.path.exists(model_path):
            url = "https://github.com/zyddnys/manga-image-translator/releases/download/beta-0.3/comictextdetector.pt"
            print(f"Downloading from {url}")
            urllib.request.urlretrieve(url, model_path)
            print("Model downloaded")
        else:
            print("Model already exists")
        
        print("Loading comic detector...")
        detector = TextDetector(model_path=model_path, input_size=1024, device='cpu')
        print("Comic detector loaded successfully")
        
        test_image = r"d:\Python\Image Subtitle\Sample\IdolA_p05.png"  # Use ASCII filename
        img = cv2.imread(test_image)
        if img is None:
            print("Failed to load image")
            return
            
        print("Running detection...")
        mask, mask_refined, blk_list = detector(img)
        print(f"Detection completed. Found {len(blk_list)} text blocks")
        
        for i, blk in enumerate(blk_list[:3]):
            x1, y1, x2, y2 = blk.xyxy
            print(f"  Block {i+1}: ({x1:.0f}, {y1:.0f}) - ({x2:.0f}, {y2:.0f})")
            
        print("Test completed successfully!")
            
    except Exception as e:
        print(f"Comic detector test failed: {e}")
        import traceback
        traceback.print_exc()

if __name__ == "__main__":
    test_comic_detector()