from supabase import create_client, Client
from app.config import get_settings

settings = get_settings()

try:
    supabase: Client = create_client(settings.supabase_url, settings.supabase_service_role_key)
except Exception as e:
    print(f"Error initializing Supabase client: {e}")
    supabase = None
