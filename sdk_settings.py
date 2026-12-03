import os

from pydantic import BaseModel, Field


class LocalDtsSettings(BaseModel):
    host_address: str = Field(min_length=1)
    taskhub: str = Field(min_length=1)


def get_settings() -> LocalDtsSettings:
    return LocalDtsSettings(
        host_address=os.environ.get("DTS_HOST_ADDRESS", "dts:8080"),
        taskhub=os.environ.get("DTS_TASKHUB", "sdk"),
    )
