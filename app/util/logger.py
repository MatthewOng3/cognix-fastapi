import inspect
import json
import sys
import logfire
from datetime import datetime
from typing import List, Optional
from app.config import settings

class AppLogger:
    COLORS = {
        "INFO": "\033[92m",     # green
        "WARN": "\033[93m",     # yellow
        "ERROR": "\033[91m",    # red
        "RESET": "\033[0m",
    }

    def __init__(self, module_name: str, project_id: Optional[str] = None, chat_session_id: Optional[str] = None, thread_id: Optional[str] = None):
        self.module_name = module_name
        self.project_id = project_id
        self.chat_session_id = chat_session_id
        self.thread_id = thread_id
        print(
            f"[AppLogger INIT] logger_module_arg={module_name} "
        )
        # Lazily configure logfire once
        # Use a scope suffix based on module_name
        #print("\nLogging Initialized ", settings.LOGFIRE_PROD_TOKEN, "for environment ", settings.ENV)
        try:
            logfire.configure(
                token=settings.LOGFIRE_PROD_TOKEN,
                environment=settings.ENV,
                service_name='cogbrain-ai-server'
            )
        except Exception as e:
            # If already configured, this will probably error — but that's okay
            print(e)
            pass

        # Create a Logfire instance with a custom scope suffix based on module
        self.logfire = logfire.with_settings(custom_scope_suffix=module_name)
    
    def set_logger_attributes(self, project_id: Optional[str] = None, chat_session_id: Optional[str] = None, thread_id: Optional[str] = None):
        self.project_id = project_id
        self.chat_session_id = chat_session_id
        self.thread_id = thread_id

    def _log(self, level: str, func_name: str, msg: str, project_id: Optional[str] = None):
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        
        # Auto-determine calling function if not provided
        if not func_name:
            frame = inspect.currentframe()
            func_name = frame.f_back.f_code.co_name if frame and frame.f_back else "unknown"

        # Compose structured message
        parts = [
            f"[{timestamp}]",
            f"[{self.module_name}:{func_name}]",
        ]

        if project_id:
            parts.append(f"[project:{project_id}]")
        parts.append(f"{level} → {msg}")

        # Apply color for readability
        color = self.COLORS.get(level, "")
        reset = self.COLORS["RESET"]
        formatted_message = f"\n{color}{' '.join(parts)}{reset}"

        print(formatted_message, file=sys.stdout if level != "ERROR" else sys.stderr)

    def format_logfire(self, func_name: str, msg: str) -> str:
        parts = [
            f"[{self.module_name}--[{func_name}] :: {msg}",
        ]

        formatted_message = f"{' '.join(parts)}"
        return formatted_message

    def info(self, func_name: str = None, *, msg: str, extra_tags: list[str] = None):
        # If msg contains braces, convert to safe JSON
        # if isinstance(msg, dict):
        #     msg = json.dumps(msg)
        
        if "%" in msg or "{" in msg:
            print("⚠️ MSG CONTAINS % or {:", msg)

        #Print Message to console
        self._log("INFO", func_name, msg, self.project_id)
        formatted_msg = self.format_logfire(func_name, msg)
        
        # Build tags
        tags = self._build_tags(func_name)
        
        # Add extra tags if provided
        if extra_tags:
            tags.extend(extra_tags)
        
        self.logfire.info(f"[{self.module_name}--[{func_name}] :: ", project_id= self.project_id, module=self.module_name, func=func_name, thread_id = self.thread_id, chat_session_id=self.chat_session_id,
            _tags=tags
        )
        
        self.logfire.info(f"{msg}", project_id= self.project_id, module=self.module_name, func=func_name, thread_id = self.thread_id, chat_session_id=self.chat_session_id,
        _tags=tags
        )

    
    def _build_tags(
        self,
        func_name: str
    ) -> List[str]:
        tags = [f"module:{self.module_name}", f"func:{func_name}"]
        if self.project_id is not None:
            tags.append(f"project_id:{self.project_id}")
        if self.chat_session_id is not None:
            tags.append(f"chat_session_id:{self.chat_session_id}")
        # if self.thread_id is not None:
        #     tags.append(f"thread_id:{self.thread_id}")
        return tags
        
    # def warn(self, func_name: str = None, *, msg: str, project_id: Optional[str] = None, chat_session_id: Optional[str] = None, thread_id: Optional[str] = None):
    #     self._log("WARN", func_name, msg, project_id)

    def error(self, func_name: str = None, *, msg: str):
        if "%" in msg:
            print("⚠️ MSG CONTAINS %:", msg)

        formatted_msg = self.format_logfire(func_name, msg)
        #self._log("ERROR", func_name, msg, self.project_id)

        # Build tags
        tags = self._build_tags(func_name)
        
        self.logfire.error(formatted_msg, project_id= self.project_id, module=self.module_name, func=func_name, thread_id = self.thread_id, chat_session_id=self.chat_session_id,
        _tags=tags
        )
