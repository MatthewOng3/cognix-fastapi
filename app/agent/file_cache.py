# app/agent/builder/file_cache.py

from typing import Dict, Optional
from dataclasses import dataclass
from datetime import datetime, timedelta

@dataclass
class CachedFile:
    """Represents a cached file with metadata."""
    path: str
    content: str
    size_bytes: int
    cached_at: datetime
    read_count: int = 0  # Track how often it's used

class FileCache:
    """
    Session-level file cache shared across agents.
    Reduces redundant file reads within a project session.
    """
    
    def __init__(self, max_size_mb: int = 50, ttl_minutes: int = 60):
        """
        Args:
            max_size_mb: Maximum cache size in MB
            ttl_minutes: Time-to-live for cached files
        """
        self.cache: Dict[str, CachedFile] = {}
        self.max_size_bytes = max_size_mb * 1024 * 1024
        self.ttl = timedelta(minutes=ttl_minutes)
        self.total_size = 0
    
    def get(self, file_path: str) -> Optional[str]:
        """
        Get file content from cache if available and not expired.
        
        Returns:
            File content if cached, None otherwise
        """
        cached_file = self.cache.get(file_path)
        
        if not cached_file:
            return None
        
        # Check if expired
        if datetime.now() - cached_file.cached_at > self.ttl:
            self.remove(file_path)
            return None
        
        # Update read count (for analytics)
        cached_file.read_count += 1
        return cached_file.content
    
    def set(self, file_path: str, content: str) -> bool:
        """
        Add file to cache. Returns False if cache is full.
        
        Args:
            file_path: Path to file
            content: File content
            
        Returns:
            True if cached successfully, False if cache is full
        """
        size_bytes = len(content.encode('utf-8'))
        
        # Check if adding this file would exceed max size
        if self.total_size + size_bytes > self.max_size_bytes:
            # Try to evict least-used files
            self._evict_lru()
            
            # Check again after eviction
            if self.total_size + size_bytes > self.max_size_bytes:
                return False  # Cache full
        
        # Remove old version if exists
        if file_path in self.cache:
            self.total_size -= self.cache[file_path].size_bytes
        
        # Add to cache
        cached_file = CachedFile(
            path=file_path,
            content=content,
            size_bytes=size_bytes,
            cached_at=datetime.now()
        )
        
        self.cache[file_path] = cached_file
        self.total_size += size_bytes
        
        return True
    
    def remove(self, file_path: str):
        """Remove file from cache."""
        if file_path in self.cache:
            self.total_size -= self.cache[file_path].size_bytes
            del self.cache[file_path]
    
    def _evict_lru(self):
        """Evict least recently used files to free up space."""
        if not self.cache:
            return
        
        # Sort by cached_at time (oldest first)
        sorted_files = sorted(
            self.cache.values(),
            key=lambda f: f.cached_at
        )
        
        # Remove oldest 20% of files
        num_to_remove = max(1, len(sorted_files) // 5)
        for cached_file in sorted_files[:num_to_remove]:
            self.remove(cached_file.path)
    
    def get_stats(self) -> Dict[str, any]:
        """Get cache statistics."""
        return {
            "total_files": len(self.cache),
            "total_size_mb": self.total_size / (1024 * 1024),
            "max_size_mb": self.max_size_bytes / (1024 * 1024),
            "utilization": (self.total_size / self.max_size_bytes) * 100,
            "most_read_files": sorted(
                [(f.path, f.read_count) for f in self.cache.values()],
                key=lambda x: x[1],
                reverse=True
            )[:10]
        }
    
    def clear(self):
        """Clear entire cache."""
        self.cache.clear()
        self.total_size = 0