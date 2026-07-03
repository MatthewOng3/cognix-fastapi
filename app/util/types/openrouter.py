from typing import TypedDict, NotRequired


class CompletionTokensDetails(TypedDict):
    reasoning_tokens: int


class CostDetails(TypedDict):
    upstream_inference_cost: float


class PromptTokensDetails(TypedDict):
    cached_tokens: int
    audio_tokens: int


class Usage(TypedDict):
    completion_tokens: int
    completion_tokens_details: CompletionTokensDetails
    cost: float
    cost_details: CostDetails
    prompt_tokens: int
    prompt_tokens_details: PromptTokensDetails
    total_tokens: int

class UsageMetadata(TypedDict):
    input_tokens: int
    output_tokens: int 
    total_tokens: int 
    