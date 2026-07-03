import base64
import os
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from typing import Optional

class EncryptionService:
    """Service for encrypting/decrypting sensitive data using AES-256-GCM"""
    
    def __init__(self):
        # Get encryption key from environment (same as NextJS)
        encryption_key_b64 = os.getenv("ENCRYPTION_KEY")
        if not encryption_key_b64:
            raise ValueError("ENCRYPTION_KEY environment variable not set")
        
        self.encryption_key = base64.b64decode(encryption_key_b64)
        self.IV_LENGTH = 16  # AES block size
        self.AUTH_TAG_LENGTH = 16  # GCM auth tag size
    
    def decrypt(self, ciphertext: str) -> str:
        """
        Decrypt a ciphertext encrypted with the NextJS encrypt function.
        
        Args:
            ciphertext: Base64-encoded string containing IV + Auth Tag + Encrypted Data
            
        Returns:
            Decrypted plaintext string
        """
        # Decode base64 to get raw bytes
        data = base64.b64decode(ciphertext)
        
        # Extract components (same layout as NextJS)
        iv = data[:self.IV_LENGTH]
        auth_tag = data[self.IV_LENGTH:self.IV_LENGTH + self.AUTH_TAG_LENGTH]
        encrypted_text = data[self.IV_LENGTH + self.AUTH_TAG_LENGTH:]
        
        # Decrypt using AES-256-GCM
        aesgcm = AESGCM(self.encryption_key)
        
        # Combine encrypted data with auth tag for GCM
        ciphertext_with_tag = encrypted_text + auth_tag
        
        # Decrypt (no additional authenticated data)
        decrypted = aesgcm.decrypt(iv, ciphertext_with_tag, None)
        
        return decrypted.decode('utf-8')
    
    def encrypt(self, text: str) -> str:
        """
        Encrypt plaintext to match NextJS format.
        
        Args:
            text: Plaintext string to encrypt
            
        Returns:
            Base64-encoded string containing IV + Auth Tag + Encrypted Data
        """
        # Generate random IV
        iv = os.urandom(self.IV_LENGTH)
        
        # Encrypt using AES-256-GCM
        aesgcm = AESGCM(self.encryption_key)
        ciphertext_with_tag = aesgcm.encrypt(iv, text.encode('utf-8'), None)
        
        # Split ciphertext and auth tag
        encrypted_text = ciphertext_with_tag[:-self.AUTH_TAG_LENGTH]
        auth_tag = ciphertext_with_tag[-self.AUTH_TAG_LENGTH:]
        
        # Combine IV + Auth Tag + Encrypted Data
        combined = iv + auth_tag + encrypted_text
        
        return base64.b64encode(combined).decode('utf-8')