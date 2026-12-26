"""The config file of one client's server, shared by server.py and wake.py."""

from pydantic import BaseModel, ConfigDict, Field

from lib.common import ProjectName


class Server(BaseModel):
    """One server. Changing its image or disk size later would replace it."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    name: str = Field(pattern=r"^[a-z][a-z0-9-]{0,30}$")
    profile: str = Field(min_length=1)
    region: str = Field(pattern=r"^[a-z]{2}-[a-z]+-[0-9]$")
    image: str = Field(pattern=r"^ami-[0-9a-f]{17}$")
    instance_type: str = Field(pattern=r"^t4g\.[a-z0-9]+$")
    disk_gib: int = Field(ge=20)
    projects: list[ProjectName] = Field(min_length=1)
    # For wake.py. It must be allowed to create a role: your full sign-in.
    wake_profile: str | None = Field(default=None, min_length=1)

    @property
    def stack(self) -> str:
        return f"sleipnr-{self.name}"
