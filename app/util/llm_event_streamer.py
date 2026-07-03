import asyncio
from datetime import datetime, timedelta

from pydantic import BaseModel


class StreamEvent(BaseModel):
    type: str
    data: dict
    timestamp: str = None

    def __init__(self, **data):
        if "timestamp" not in data:
            data["timestamp"] = datetime.now().isoformat()
        super().__init__(**data)

class LlmEventStreamer:
    def __init__(self):
        self.queue = asyncio.Queue()
        self.done = False

    async def __aiter__(self):
        """Asynchronous generator for SSE streaming"""
        try:
            while not self.done:
                try:
                    # Wait for the next event, with a small timeout to allow graceful shutdown
                    event: StreamEvent = await asyncio.wait_for(self.queue.get(), timeout=0.25)
                except asyncio.TimeoutError:
                    continue

                # Format SSE message
                message = f"data: {event.model_dump_json()}\n\n"

                # Flush one message immediately (critical for browser streaming)
                yield message

                # Handle completion flag
                if event.type.upper() in ("DONE", "COMPLETE", "FINISH"):
                    self.done = True

        except asyncio.CancelledError:
            # Handle cancellation gracefully (client disconnect)
            print("Streaming cancelled by client.")
        finally:
            # Optional cleanup logic
            self.done = True

    def emit_event(self, event: StreamEvent):
        """Add event to queue for streaming"""
        if self.done:
            return
        try:
            self.queue.put_nowait(event)
        except asyncio.QueueFull:
            print("Warning: Event queue full, dropping event")
        except Exception as e:
            print(f"Error (emit_event): {e}")

    # async def __aiter__(self):
    #     while True:
    #         if self.done:
    #             return
    #         if self.queue.empty():
    #             await asyncio.sleep(0.1)
    #             continue
    #         response = ""
    #         start_time = datetime.now()
    #         while not self.queue.empty() or not self.done:#and (start_time - datetime.now()) < timedelta(seconds=1.5):
    #             event: StreamEvent = await self.queue.get()
    #             yield f"data: {event.model_dump_json()}\n\n"
    #             response += f"data: {event.model_dump_json()}\n"
    #             if event.type == "DONE":
    #                 self.done = True
    #             if event.type == "tool_call_complete":
    #                 break
    #         yield response
    #         #await asyncio.sleep(1)  # ensures event loop flushes

    # def emit_event(self, event: StreamEvent):
    #     """Add event to queue for streaming"""
    #     try:
    #         self.queue.put_nowait(event)
    #     except asyncio.QueueFull:
    #         print("Error (emit_event): Queue is full")
    #     except Exception as e:
    #         print("Error (emit_event)", e)

    def emit_stream_event(self, event_type: str, data: dict):
        """Emit a tool-related event"""
        self.emit_event(StreamEvent(type=event_type, data=data))
