#================= OPEN ROUTER MODELS CONFIG ================= 
from typing import Dict
from pydantic import BaseModel, Field


class ModelConfig(BaseModel):
    """
    Represents token pricing information for a specific LLM model on OpenRouter.
    All prices are in USD per 1 million tokens.
    """
    id: str = Field(..., description="The OpenRouter model ID (e.g. 'openai/gpt-5')")
    model_name: str = Field(..., description="Friendly name for the model")
    input_usd_per_mill: float = Field(..., description="Cost per 1M input tokens (USD)")
    output_usd_per_mill: float = Field(..., description="Cost per 1M output tokens (USD)")
    caching: bool = Field(default=False, description="Whether this model supports caching")
    max_context: int = Field(..., description="Maximum context window in tokens, input + output")
    tool_support: bool = Field(default=False, description="Whether this model supports tool calls")

## ---- Models ---
MODEL_CONFIG: Dict[str, ModelConfig] = {
    "anthropic/claude-3.5-sonnet": ModelConfig(
        id="anthropic/claude-3.5-sonnet",
        model_name="Claude 3.5 Sonnet",
        input_usd_per_mill=3.0,
        output_usd_per_mill=15.0,
        caching=True,
        max_context=200000,
        tool_support=True
    ),
    "anthropic/claude-sonnet-4.5": ModelConfig(
        id="anthropic/claude-sonnet-4.5",
        model_name="Claude Sonnet 4.5",
        input_usd_per_mill=3.0,
        output_usd_per_mill=15.0,
        caching=True,
        max_context=1000000,
        tool_support=True
    ),
    "anthropic/claude-sonnet-4.6": ModelConfig(
        id="anthropic/claude-sonnet-4.6",
        model_name="Claude Sonnet 4.6",
        input_usd_per_mill=3.0,
        output_usd_per_mill=15.0,
        caching=True,
        max_context=1000000,
        tool_support=True
    ),
    "openai/gpt-5": ModelConfig(
        id="openai/gpt-5",
        model_name="GPT-5",
        input_usd_per_mill=1.25,
        output_usd_per_mill=10.0,
        caching=True,
        max_context=400000,
        tool_support=True
    ),
    "google/gemini-3-pro-preview": ModelConfig(
        id="google/gemini-3-pro-preview",
        model_name="Gemini 3",
        input_usd_per_mill=2.0,
        output_usd_per_mill=12.0,
        caching=True,
        max_context=1050000,
        tool_support=True
    ),
    "google/gemini-3-flash-preview": ModelConfig(
        id="google/gemini-3-flash-preview",
        model_name="Gemini 3 Flash",
        input_usd_per_mill=0.5,
        output_usd_per_mill=3.0,
        caching=True,
        max_context=1050000,
        tool_support=True
    ),
    "openai/gpt-4o-mini": ModelConfig(
        id="openai/gpt-4o-mini",
        model_name="GPT-4o Mini",
        input_usd_per_mill=0.15,
        output_usd_per_mill=0.60,
        caching=False,
        max_context=128000,
        tool_support=True
    ),
    "nvidia/nemotron-nano-12b-v2-vl:free": ModelConfig(
        id="nvidia/nemotron-nano-12b-v2-vl:free",
        model_name="Nvidia Nemotron Nano",
        input_usd_per_mill=0,
        output_usd_per_mill=0,
        caching=False,
        max_context=128000,
        tool_support=True
    ),
    "openai/gpt-5-mini": ModelConfig(
        id="openai/gpt-5-mini",
        model_name="OpenAI GPT 5 Mini",
        input_usd_per_mill=0.25,
        output_usd_per_mill=2,
        caching=True,
        max_context=400000,
        tool_support=True
    )
}


# REASONING_LLM_MODEL ="anthropic/claude-3.5-sonnet"
# REASONING_LLM_MODEL = "anthropic/claude-sonnet-4",

#REASONING_LLM_MODEL = "openai/gpt-5"
#REASONING_LLM_MODEL = "google/gemini-3-flash-preview"
REASONING_LLM_MODEL = "anthropic/claude-sonnet-4.6"
#REASONING_LLM_MODEL = "openai/gpt-5-mini"

#CODING_LLM_MODEL = "anthropic/claude-3.5-sonnet"
# CODING_LLM_MODEL = "anthropic/claude-sonnet-4"
CODING_LLM_MODEL = "anthropic/claude-sonnet-4.6"
#CODING_LLM_MODEL = "openai/gpt-5-mini"
# CODING_LLM_MODEL = "openai/gpt-5"

FREE_LLM_MODEL = "nvidia/nemotron-nano-12b-v2-vl:free"

# QUICK_LLM_MODEL = "openai/gpt-5-mini"
QUICK_LLM_MODEL = "google/gemini-3-flash-preview"
