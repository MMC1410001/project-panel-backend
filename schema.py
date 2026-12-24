from pydantic import BaseModel, Field, AnyUrl
from typing import Optional
from datetime import datetime
from enum import Enum
from bson import ObjectId


class AgentStatus(str, Enum):
    ACTIVE = "Active"
    MAINTENANCE = "Maintenance"
    DOWN = "Down"


class AgentBase(BaseModel):
    name: str = Field(..., example="Acmevoice Arabic")
    description: Optional[str] = Field(None, example="Voice AI with Arabic speech capabilities")
    frontend_link: Optional[AnyUrl] = Field(None, example="https://api.example.com/")
    backend_link: Optional[AnyUrl] = Field(None, example="https://api.example.com/")
    status: AgentStatus = Field(default=AgentStatus.ACTIVE)


class AgentCreate(AgentBase):
    pass


class AgentUpdate(BaseModel):
    name: Optional[str]
    description: Optional[str]
    frontend_link: Optional[AnyUrl]
    backend_link: Optional[AnyUrl]
    status: Optional[AgentStatus]


class AgentOut(AgentBase):
    id: str = Field(..., alias="_id")
    created_at: datetime
    updated_at: Optional[datetime]
    # Internal tracking fields (not in AgentCreate/AgentUpdate)
    consecutive_failures: Optional[int] = Field(default=0)
    last_health_check: Optional[datetime] = None
    last_health_status: Optional[bool] = None
    last_error_message: Optional[str] = None

    class Config:
        allow_population_by_field_name = True
        json_encoders = {ObjectId: str}
        orm_mode = True


class KPIResponse(BaseModel):
    total: int
    active: int
    maintenance: int
    down: int


class PlatformRole(str, Enum):
    ADMIN = "admin"
    SALES = "sales"
    USER = "user"


class PlatformRoleCreate(BaseModel):
    user_id: str = Field(..., example="firebase_uid_123")
    role: PlatformRole = Field(..., example=PlatformRole.USER)


class PlatformRoleCreateByEmail(BaseModel):
    email: str = Field(..., example="user@example.com")
    role: PlatformRole = Field(..., example=PlatformRole.USER)


class PlatformRoleOut(BaseModel):
    id: str = Field(..., alias="_id")
    user_id: str
    role: PlatformRole
    created_at: datetime
    updated_at: Optional[datetime]

    class Config:
        allow_population_by_field_name = True
        json_encoders = {ObjectId: str}
        orm_mode = True


class UserAgentAssignmentCreate(BaseModel):
    user_id: str = Field(..., example="firebase_uid_123")
    agent_id: str = Field(..., example="agent_object_id")


class UserAgentAssignmentOut(BaseModel):
    id: str = Field(..., alias="_id")
    user_id: str
    agent_id: str
    assigned_by: str
    assigned_at: datetime

    class Config:
        allow_population_by_field_name = True
        json_encoders = {ObjectId: str}
        orm_mode = True


class UserInfo(BaseModel):
    user_id: str
    email: str
    role: Optional[PlatformRole] = None
    assigned_agent_ids: list[str] = Field(default_factory=list)


class User(BaseModel):
    user_id: str = Field(..., example="firebase_uid_123")
    email: str = Field(..., example="user@example.com")
    name: Optional[str] = Field(None, example="John Doe")
    photo_url: Optional[str] = Field(None, example="https://example.com/photo.jpg")
    created_at: datetime
    updated_at: Optional[datetime]
    last_login: Optional[datetime] = None
    login_count: int = Field(default=0)


class UserOut(BaseModel):
    id: str = Field(..., alias="_id")
    user_id: str
    email: str
    name: Optional[str] = None
    photo_url: Optional[str] = None
    created_at: datetime
    updated_at: Optional[datetime]
    last_login: Optional[datetime] = None
    login_count: int = 0
    role: Optional[PlatformRole] = None  # Joined from platform_roles

    class Config:
        allow_population_by_field_name = True
        json_encoders = {ObjectId: str}
        orm_mode = True


class WhitelistEmailCreate(BaseModel):
    email: str = Field(..., example="user@example.com")


class WhitelistEmailOut(BaseModel):
    id: str = Field(..., alias="_id")
    email: str
    created_at: datetime
    created_by: Optional[str] = None

    class Config:
        allow_population_by_field_name = True
        json_encoders = {ObjectId: str}
        orm_mode = True


class LoginAttemptOut(BaseModel):
    id: str = Field(..., alias="_id")
    email: str
    user_id: Optional[str] = None
    success: bool
    reason: Optional[str] = None
    attempted_at: datetime
    ip_address: Optional[str] = None

    class Config:
        allow_population_by_field_name = True
        json_encoders = {ObjectId: str}
        orm_mode = True