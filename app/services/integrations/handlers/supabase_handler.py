from __future__ import annotations

from typing import Dict, Any
from abc import ABC, abstractmethod

from app.services.integrations.integration_service import IntegrationState


class IntegrationHandler(ABC):
    """Base class for integration handlers"""
    
    @abstractmethod
    async def validate_credentials(self, credentials: Dict[str, Any]) -> bool:
        """Validate the provided credentials"""
        pass
    
    @abstractmethod
    async def test_connection(self, credentials: Dict[str, Any]) -> bool:
        """Test the connection with the service"""
        pass
    
    @abstractmethod
    def get_setup_instructions(self) -> str:
        """Get instructions for setting up the integration"""
        pass


class SupabaseIntegrationHandler(IntegrationHandler):
    """Handler for Supabase integrations"""
    
    def get_setup_instructions(self) -> str:
        return """
        To set up Supabase integration:
        
        1. Go to https://supabase.com and create a new project
        2. Go to Project Settings > API
        3. Copy your Project URL and Service Role Key
        4. Provide these credentials to complete the integration
        
        Required credentials:
        - project_url: Your Supabase project URL
        - service_role_key: Your service role key (not the anon key)
        """
    
    async def validate_credentials(self, credentials: Dict[str, Any]) -> bool:
        """Validate Supabase credentials"""
        required_keys = ["project_url", "service_role_key"]
        return all(key in credentials for key in required_keys)
    
    async def test_connection(self, credentials: Dict[str, Any]) -> bool:
        """Test Supabase connection"""
        try:
            # This would test the actual Supabase connection
            # For now, we'll just validate the format
            project_url = credentials.get("project_url", "")
            service_key = credentials.get("service_role_key", "")
            
            return (
                project_url.startswith("https://") and 
                "supabase.co" in project_url and
                len(service_key) > 20  # Basic validation
            )
        except Exception:
            return False


class StripeIntegrationHandler(IntegrationHandler):
    """Handler for Stripe integrations"""
    
    def get_setup_instructions(self) -> str:
        return """
        To set up Stripe integration:
        
        1. Go to https://stripe.com and create an account
        2. Go to Developers > API Keys
        3. Copy your Publishable Key and Secret Key
        4. Provide these credentials to complete the integration
        
        Required credentials:
        - publishable_key: Your Stripe publishable key
        - secret_key: Your Stripe secret key
        """
    
    async def validate_credentials(self, credentials: Dict[str, Any]) -> bool:
        required_keys = ["publishable_key", "secret_key"]
        return all(key in credentials for key in required_keys)
    
    async def test_connection(self, credentials: Dict[str, Any]) -> bool:
        try:
            # This would test the actual Stripe connection
            publishable_key = credentials.get("publishable_key", "")
            secret_key = credentials.get("secret_key", "")
            
            return (
                publishable_key.startswith("pk_") and
                secret_key.startswith("sk_")
            )
        except Exception:
            return False
