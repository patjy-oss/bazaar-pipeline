import os
import requests
from dotenv import load_dotenv

load_dotenv()
api_key = os.getenv("HYPIXEL_API_KEY")
res = requests.get("https://api.hypixel.net/v2/skyblock/firesales", headers={"API-Key": api_key})
print(res.json())
