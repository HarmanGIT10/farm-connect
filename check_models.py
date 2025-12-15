import os
import google.generativeai as genai
from dotenv import load_dotenv

# 1. Load environment variables
load_dotenv()

api_key = os.getenv("GEMINI_API_KEY")

if not api_key:
    print("\n❌ ERROR: GEMINI_API_KEY is missing from .env file!")
else:
    print(f"\n✅ Found API Key: {api_key[:5]}...")
    
    # 2. Configure Gemini
    genai.configure(api_key=api_key)

    print("\n📡 Connecting to Google... Listing available models:\n")
    
    try:
        # 3. List models that support text generation (Chat)
        found_any = False
        for m in genai.list_models():
            if 'generateContent' in m.supported_generation_methods:
                print(f"👉 {m.name}")
                found_any = True
        
        if not found_any:
            print("⚠️ No chat models found. Your API key might not have access yet.")

    except Exception as e:
        print(f"❌ Connection Error: {e}")

    print("\n------------------------------------------------")