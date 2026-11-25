from pydantic import BaseModel, ConfigDict, Field


class Pricing(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    currency: str = Field(pattern=r'^(CNY|USD)$')
    input_per_million: float = Field(ge=0, le=100000)
    output_per_million: float = Field(ge=0, le=100000)
