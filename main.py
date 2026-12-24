import uvicorn
import asyncio
import logging
from datetime import datetime, timezone, timedelta
from fastapi import FastAPI, HTTPException, Request, status, Depends
from fastapi.responses import StreamingResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from motor.motor_asyncio import AsyncIOMotorClient
from dotenv import load_dotenv
import os
from bson import ObjectId

from schema import (
    AgentCreate, AgentUpdate, AgentOut, KPIResponse, AgentStatus,
    PlatformRole, PlatformRoleCreate, PlatformRoleCreateByEmail, PlatformRoleOut,
    UserAgentAssignmentCreate, UserAgentAssignmentOut, UserInfo, UserOut,
    WhitelistEmailCreate, WhitelistEmailOut, LoginAttemptOut
)
from notifier import broadcaster
from monitor import initialize_monitor, start_monitoring, stop_monitoring
from auth import initialize_firebase, get_user_from_token
from firebase_admin import auth
from auth_middleware import get_current_user, require_admin, require_sales, require_user, set_db_instance
from typing import Optional

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# -------------------------------------------------------------------
# Timezone Configuration - Indian Standard Time (IST)
# -------------------------------------------------------------------
IST = timezone(timedelta(hours=5, minutes=30))

def get_ist_now():
    """Get current datetime in Indian Standard Time (IST)"""
    return datetime.now(IST)

# -------------------------------------------------------------------
# Load environment variables
# -------------------------------------------------------------------
load_dotenv()

MONGO_URI = os.getenv("MONGO_URI") or os.getenv("MONGODB_URI")
MONGO_DB = os.getenv("MONGO_DB", "acmevoice_control")

# -------------------------------------------------------------------
# Initialize FastAPI and MongoDB Client
# -------------------------------------------------------------------
app = FastAPI(title="AcmevoiceControl Agents Admin API", version="1.0")

client = AsyncIOMotorClient(MONGO_URI)
db = client[MONGO_DB]
agents_collection = db.agents
platform_roles_collection = db.platform_roles
user_agent_assignments_collection = db.user_agent_assignments
users_collection = db.users
whitelist_collection = db.whitelist
login_attempts_collection = db.login_attempts

# Initialize Firebase Admin SDK
try:
    initialize_firebase()
    logger.info("Firebase Admin SDK initialized")
except Exception as e:
    logger.warning(f"Firebase Admin SDK initialization failed: {str(e)}")

# Set database instance for auth middleware
set_db_instance(db)

# Initialize monitoring service
initialize_monitor(agents_collection)

# Create indexes for platform_roles, user_agent_assignments, users, whitelist, and login_attempts
async def create_indexes():
    """Create database indexes on startup"""
    try:
        await platform_roles_collection.create_index("user_id", unique=True)
        await user_agent_assignments_collection.create_index("user_id")
        await user_agent_assignments_collection.create_index([("user_id", 1), ("agent_id", 1)], unique=True)
        await users_collection.create_index("user_id", unique=True)
        await users_collection.create_index("email", unique=True)
        await whitelist_collection.create_index("email", unique=True)
        await login_attempts_collection.create_index("email")
        await login_attempts_collection.create_index("attempted_at")
        logger.info("Database indexes created")
    except Exception as e:
        logger.warning(f"Index creation failed (may already exist): {str(e)}")

# -------------------------------------------------------------------
# Enable CORS for your frontend dashboard
# -------------------------------------------------------------------
# app.add_middleware(
#     CORSMiddleware,
#     allow_origins=["*"],  # restrict later for security
#     allow_credentials=True,
#     allow_methods=["*"],
#     allow_headers=["*"],
#     expose_headers=["*"],
# )

origins = [
    "http://localhost:8080",
    "http://localhost:8070",
    "https://api.example.com",
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# -------------------------------------------------------------------
# Utility function
# -------------------------------------------------------------------
def serialize_agent(agent):
    if not agent:
        return None
    agent["_id"] = str(agent["_id"])
    return agent


# -------------------------------------------------------------------
# Authentication Endpoints
# -------------------------------------------------------------------
@app.post("/auth/verify", response_model=UserInfo, tags=["Authentication"])
async def verify_auth(token: dict, request: Request):
    """
    Verify Firebase token and return user info with role and assigned agents
    Also saves/updates user details in MongoDB users collection
    Checks whitelist before allowing login
    Saves all login attempts (both successful and failed) to login_attempts collection
    Expects: {"token": "firebase_id_token"}
    """
    logger.info("POST /auth/verify - Verifying token")
    
    now = get_ist_now()
    email = None
    user_id = None
    ip_address = request.client.host if request.client else None
    
    try:
        firebase_token = token.get("token")
        if not firebase_token:
            raise HTTPException(status_code=400, detail="Token is required")
        
        # Get user info from token (includes name and photo_url)
        user_info = get_user_from_token(firebase_token)
        user_id = user_info["user_id"]
        email = user_info["email"]
        name = user_info.get("name")
        photo_url = user_info.get("photo_url")
        
        logger.info(f"POST /auth/verify - User info from token: user_id={user_id}, email={email}, name={name}, photo_url={photo_url}")
        
        # Check if email is whitelisted
        whitelist_entry = await whitelist_collection.find_one({"email": email.lower()})
        if not whitelist_entry:
            # Email not whitelisted - save failed attempt and reject
            login_attempt_doc = {
                "email": email.lower(),
                "user_id": user_id,
                "success": False,
                "reason": "Email not whitelisted",
                "attempted_at": now,
                "ip_address": ip_address
            }
            await login_attempts_collection.insert_one(login_attempt_doc)
            logger.warning(f"POST /auth/verify - Login attempt rejected: {email} not whitelisted")
            raise HTTPException(
                status_code=403, 
                detail="Access denied. Your email is not whitelisted. Please contact administrator."
            )
        
        # Email is whitelisted - proceed with login
        # name and photo_url are already fetched from get_user_from_token
        
        # Save or update user in MongoDB
        existing_user = await users_collection.find_one({"user_id": user_id})
        
        if existing_user:
            # Update existing user - update name, photo_url, last_login and increment login_count
            update_data = {
                "email": email,  # Update email in case it changed
                "last_login": now,
                "updated_at": now
            }
            if name:
                update_data["name"] = name
            if photo_url:
                update_data["photo_url"] = photo_url
            
            await users_collection.update_one(
                {"user_id": user_id},
                {
                    "$set": update_data,
                    "$inc": {"login_count": 1}
                }
            )
            logger.info(f"POST /auth/verify - Updated user login info for {email}")
        else:
            # Create new user record
            user_doc = {
                "user_id": user_id,
                "email": email,
                "name": name,
                "photo_url": photo_url,
                "created_at": now,
                "updated_at": now,
                "last_login": now,
                "login_count": 1
            }
            await users_collection.insert_one(user_doc)
            logger.info(f"POST /auth/verify - Created new user record for {email}")
        
        # Fetch user role - check by user_id first, then by email (for migration)
        role_doc = await platform_roles_collection.find_one({"user_id": user_id})
        if not role_doc:
            # Check if role exists with email as user_id (created before Firebase account existed)
            role_doc = await platform_roles_collection.find_one({"user_id": email.lower()})
            if role_doc:
                # Migrate role from email to actual Firebase user_id
                await platform_roles_collection.update_one(
                    {"user_id": email.lower()},
                    {"$set": {"user_id": user_id, "updated_at": now}}
                )
                role_doc = await platform_roles_collection.find_one({"user_id": user_id})
                logger.info(f"POST /auth/verify - Migrated role from email to user_id {user_id}")
        
        role = role_doc.get("role") if role_doc else None
        
        # Fetch assigned agent IDs
        assignments = await user_agent_assignments_collection.find({"user_id": user_id}).to_list(1000)
        assigned_agent_ids = [str(a["agent_id"]) for a in assignments]
        
        # Save successful login attempt
        login_attempt_doc = {
            "email": email.lower(),
            "user_id": user_id,
            "success": True,
            "reason": None,
            "attempted_at": now,
            "ip_address": ip_address
        }
        await login_attempts_collection.insert_one(login_attempt_doc)
        logger.info(f"POST /auth/verify - Successful login for {email}")
        
        return UserInfo(
            user_id=user_id,
            email=email,
            role=PlatformRole(role) if role else None,
            assigned_agent_ids=assigned_agent_ids
        )
    except HTTPException:
        # Re-raise HTTP exceptions (including whitelist rejection)
        raise
    except ValueError as e:
        # Token verification failed - save failed attempt
        if email:
            login_attempt_doc = {
                "email": email.lower(),
                "user_id": user_id,
                "success": False,
                "reason": f"Token verification failed: {str(e)}",
                "attempted_at": now,
                "ip_address": ip_address
            }
            await login_attempts_collection.insert_one(login_attempt_doc)
        logger.error(f"POST /auth/verify - Token verification failed: {str(e)}")
        raise HTTPException(status_code=401, detail=str(e))
    except Exception as e:
        # Save failed attempt for any other error
        if email:
            login_attempt_doc = {
                "email": email.lower() if email else "unknown",
                "user_id": user_id,
                "success": False,
                "reason": f"Internal error: {str(e)}",
                "attempted_at": now,
                "ip_address": ip_address
            }
            await login_attempts_collection.insert_one(login_attempt_doc)
        logger.error(f"POST /auth/verify - Error: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail="Internal server error")


# -------------------------------------------------------------------
# CRUD Endpoints
# -------------------------------------------------------------------
@app.post("/agents/", response_model=AgentOut, status_code=status.HTTP_201_CREATED, tags=["Agents"])
async def create_agent(payload: AgentCreate, current_user: dict = Depends(require_admin)):
    logger.info(f"POST /agents/ - Creating new agent: {payload.name}")
    
    try:
        existing = await agents_collection.find_one({"name": payload.name})
        if existing:
            logger.warning(f"POST /agents/ - Agent creation failed: Name '{payload.name}' already exists")
            raise HTTPException(status_code=400, detail="Agent with this name already exists")

        doc = payload.dict()
        doc["created_at"] = get_ist_now()
        doc["updated_at"] = get_ist_now()
        # Initialize health tracking fields
        doc["consecutive_failures"] = 0
        doc["last_health_check"] = None
        doc["last_health_status"] = None
        doc["last_error_message"] = None
        
        logger.debug(f"POST /agents/ - Agent data: name={payload.name}, status={payload.status}, frontend={payload.frontend_link}, backend={payload.backend_link}")
        
        result = await agents_collection.insert_one(doc)
        created_agent = await agents_collection.find_one({"_id": result.inserted_id})
        
        logger.info(f"POST /agents/ - Agent created successfully: {payload.name} (ID: {result.inserted_id})")
        
        asyncio.create_task(broadcaster.broadcast("agent_created", serialize_agent(created_agent)))
        return serialize_agent(created_agent)
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"POST /agents/ - Error creating agent '{payload.name}': {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail="Internal server error while creating agent")


@app.get("/agents/", response_model=list[AgentOut], tags=["Agents"])
async def list_agents(
    status: str = None,
    q: str = None,
    current_user: dict = Depends(require_user)
):
    logger.info(f"GET /agents/ - Listing agents (status={status}, search={q}, user={current_user.get('user_id')})")
    
    try:
        query = {}
        if status:
            if status not in [s.value for s in AgentStatus]:
                logger.warning(f"GET /agents/ - Invalid status filter: {status}")
                raise HTTPException(status_code=400, detail="Invalid status")
            query["status"] = status
        if q:
            query["$or"] = [
                {"name": {"$regex": q, "$options": "i"}},
                {"description": {"$regex": q, "$options": "i"}}
            ]
        
        user_role = current_user.get("role")
        user_id = current_user.get("user_id")
        
        # Filter by role: User only sees assigned agents
        if user_role == PlatformRole.USER.value:
            # Get assigned agent IDs
            assignments = await user_agent_assignments_collection.find({"user_id": user_id}).to_list(1000)
            logger.info(f"GET /agents/ - Found {len(assignments)} assignments for user {user_id}")
            
            if not assignments:
                # No assignments, return empty list
                logger.info(f"GET /agents/ - No assignments found for user {user_id}, returning empty list")
                return []
            
            # Convert agent_id strings to ObjectId, handling any errors
            assigned_agent_ids = []
            for assignment in assignments:
                try:
                    agent_id = assignment.get("agent_id")
                    if agent_id:
                        # Handle both string and ObjectId formats
                        if isinstance(agent_id, str):
                            assigned_agent_ids.append(ObjectId(agent_id))
                        else:
                            assigned_agent_ids.append(agent_id)
                except Exception as e:
                    logger.warning(f"GET /agents/ - Invalid agent_id in assignment: {assignment.get('agent_id')}, error: {str(e)}")
                    continue
            
            if assigned_agent_ids:
                query["_id"] = {"$in": assigned_agent_ids}
                logger.info(f"GET /agents/ - Filtering agents by {len(assigned_agent_ids)} assigned agent IDs")
            else:
                # No valid assignments, return empty list
                logger.info(f"GET /agents/ - No valid agent IDs found, returning empty list")
                return []
        
        agents = await agents_collection.find(query).sort("created_at", -1).to_list(1000)
        logger.info(f"GET /agents/ - Found {len(agents)} agents for role {user_role}")
        return [serialize_agent(a) for a in agents]
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"GET /agents/ - Error listing agents: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail="Internal server error while listing agents")


@app.get("/agents/{agent_id}", response_model=AgentOut, tags=["Agents"])
async def get_agent(agent_id: str, current_user: dict = Depends(require_user)):
    logger.info(f"GET /agents/{agent_id} - Fetching agent")
    
    try:
        agent = await agents_collection.find_one({"_id": ObjectId(agent_id)})
        if not agent:
            logger.warning(f"GET /agents/{agent_id} - Agent not found")
            raise HTTPException(status_code=404, detail="Agent not found")
        
        # Check if user has access (for USER role)
        user_role = current_user.get("role")
        user_id = current_user.get("user_id")
        if user_role == PlatformRole.USER.value:
            assignment = await user_agent_assignments_collection.find_one({
                "user_id": user_id,
                "agent_id": agent_id
            })
            if not assignment:
                raise HTTPException(status_code=403, detail="Access denied: Agent not assigned to user")
        
        logger.info(f"GET /agents/{agent_id} - Agent found: {agent.get('name', 'Unknown')}")
        return serialize_agent(agent)
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"GET /agents/{agent_id} - Error fetching agent: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail="Internal server error while fetching agent")


@app.put("/agents/{agent_id}", response_model=AgentOut, tags=["Agents"])
async def update_agent(agent_id: str, payload: AgentUpdate, current_user: dict = Depends(require_admin)):
    logger.info(f"PUT /agents/{agent_id} - Updating agent")
    
    try:
        update_data = {k: v for k, v in payload.dict(exclude_unset=True).items()}
        if not update_data:
            logger.warning(f"PUT /agents/{agent_id} - No fields to update")
            raise HTTPException(status_code=400, detail="No fields to update")

        logger.debug(f"PUT /agents/{agent_id} - Update fields: {list(update_data.keys())}")
        
        # If status is being manually changed, reset consecutive_failures if setting to Active
        # This allows the health check to properly track failures again
        if "status" in update_data:
            if update_data["status"] == AgentStatus.ACTIVE.value:
                logger.info(f"PUT /agents/{agent_id} - Status manually set to Active, resetting consecutive_failures")
                update_data["consecutive_failures"] = 0
                update_data["last_error_message"] = None
            elif update_data["status"] == AgentStatus.MAINTENANCE.value:
                logger.info(f"PUT /agents/{agent_id} - Status manually set to Maintenance, health checks will be skipped")
        
        update_data["updated_at"] = get_ist_now()
        result = await agents_collection.update_one({"_id": ObjectId(agent_id)}, {"$set": update_data})
        
        if result.matched_count == 0:
            logger.warning(f"PUT /agents/{agent_id} - Agent not found")
            raise HTTPException(status_code=404, detail="Agent not found")

        updated_agent = await agents_collection.find_one({"_id": ObjectId(agent_id)})
        agent_name = updated_agent.get("name", "Unknown") if updated_agent else "Unknown"
        
        logger.info(f"PUT /agents/{agent_id} - Agent updated successfully: {agent_name}")
        
        asyncio.create_task(broadcaster.broadcast("agent_updated", serialize_agent(updated_agent)))
        return serialize_agent(updated_agent)
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"PUT /agents/{agent_id} - Error updating agent: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail="Internal server error while updating agent")


@app.delete("/agents/{agent_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["Agents"])
async def delete_agent(agent_id: str, current_user: dict = Depends(require_admin)):
    logger.info(f"DELETE /agents/{agent_id} - Deleting agent")
    
    try:
        deleted_agent = await agents_collection.find_one_and_delete({"_id": ObjectId(agent_id)})
        if not deleted_agent:
            logger.warning(f"DELETE /agents/{agent_id} - Agent not found")
            raise HTTPException(status_code=404, detail="Agent not found")

        agent_name = deleted_agent.get("name", "Unknown")
        logger.info(f"DELETE /agents/{agent_id} - Agent deleted successfully: {agent_name}")
        
        asyncio.create_task(broadcaster.broadcast("agent_deleted", serialize_agent(deleted_agent)))
        return JSONResponse(status_code=status.HTTP_204_NO_CONTENT, content=None)
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"DELETE /agents/{agent_id} - Error deleting agent: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail="Internal server error while deleting agent")

# -------------------------------------------------------------------
# KPI Endpoint
# -------------------------------------------------------------------
@app.get("/kpi", response_model=KPIResponse, tags=["Agents"])
async def get_kpi(current_user: dict = Depends(require_user)):
    logger.info(f"GET /kpi - Fetching KPI metrics for user {current_user.get('user_id')}")
    
    try:
        user_role = current_user.get("role")
        user_id = current_user.get("user_id")
        
        # Build query based on role
        query = {}
        if user_role == PlatformRole.USER.value:
            # User only sees assigned agents
            assignments = await user_agent_assignments_collection.find({"user_id": user_id}).to_list(1000)
            assigned_agent_ids = [ObjectId(a["agent_id"]) for a in assignments]
            if assigned_agent_ids:
                query["_id"] = {"$in": assigned_agent_ids}
            else:
                # No assignments, return zeros
                return KPIResponse(total=0, active=0, maintenance=0, down=0)
        
        total = await agents_collection.count_documents(query)
        active_query = {**query, "status": AgentStatus.ACTIVE.value}
        maintenance_query = {**query, "status": AgentStatus.MAINTENANCE.value}
        down_query = {**query, "status": AgentStatus.DOWN.value}
        
        active = await agents_collection.count_documents(active_query)
        maintenance = await agents_collection.count_documents(maintenance_query)
        down = await agents_collection.count_documents(down_query)
        
        logger.info(f"GET /kpi - KPI metrics: total={total}, active={active}, maintenance={maintenance}, down={down}")
        return KPIResponse(total=total, active=active, maintenance=maintenance, down=down)
    except Exception as e:
        logger.error(f"GET /kpi - Error fetching KPI: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail="Internal server error while fetching KPI")

# -------------------------------------------------------------------
# SSE Notifications (real-time)
# -------------------------------------------------------------------
@app.get("/stream", tags=["Agents"])
async def stream(request: Request):
    logger.info("GET /stream - SSE connection established")
    client_q = broadcaster.register()

    async def event_generator():
        try:
            while True:
                if await request.is_disconnected():
                    logger.info("GET /stream - SSE connection closed by client")
                    break
                try:
                    data = await asyncio.wait_for(client_q.get(), timeout=15.0)
                    logger.debug(f"GET /stream - Broadcasting event: {data[:100] if len(str(data)) > 100 else data}")
                    yield f"data: {data}\n\n"
                except asyncio.TimeoutError:
                    yield ": keep-alive\n\n"
                    continue
        finally:
            broadcaster.unregister(client_q)
            logger.info("GET /stream - SSE connection unregistered")

    return StreamingResponse(event_generator(), media_type="text/event-stream")


# -------------------------------------------------------------------
# Role Management Endpoints
# -------------------------------------------------------------------
@app.get("/roles/", response_model=list[PlatformRoleOut], tags=["Roles"])
async def list_roles(current_user: dict = Depends(require_sales)):
    """List all platform roles (admin/sales)
    
    - Admin: Can see all roles (admin, sales, user)
    - Sales: Can only see user roles
    """
    user_role = current_user.get("role")
    logger.info(f"GET /roles/ - Listing roles (requested by {user_role})")
    
    try:
        # Sales can only see "user" roles, admin can see all
        if user_role == PlatformRole.SALES.value:
            query = {"role": PlatformRole.USER.value}
            logger.info("GET /roles/ - Filtering to show only 'user' roles for sales")
        else:
            query = {}
            logger.info("GET /roles/ - Showing all roles for admin")
        
        roles = await platform_roles_collection.find(query).sort("created_at", -1).to_list(1000)
        result = []
        for role in roles:
            role["_id"] = str(role["_id"])
            result.append(role)
        return result
    except Exception as e:
        logger.error(f"GET /roles/ - Error: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail="Internal server error")


@app.post("/roles/", response_model=PlatformRoleOut, status_code=status.HTTP_201_CREATED, tags=["Roles"])
async def create_role(payload: PlatformRoleCreate, current_user: dict = Depends(require_admin)):
    """Create or update a platform role (admin only)"""
    logger.info(f"POST /roles/ - Creating/updating role for user {payload.user_id}")
    
    try:
        existing = await platform_roles_collection.find_one({"user_id": payload.user_id})
        
        role_doc = {
            "user_id": payload.user_id,
            "role": payload.role.value,
            "updated_at": get_ist_now()
        }
        
        if existing:
            # Update existing role
            role_doc["created_at"] = existing.get("created_at", get_ist_now())
            await platform_roles_collection.update_one(
                {"user_id": payload.user_id},
                {"$set": role_doc}
            )
            result = await platform_roles_collection.find_one({"user_id": payload.user_id})
        else:
            # Create new role
            role_doc["created_at"] = get_ist_now()
            result = await platform_roles_collection.insert_one(role_doc)
            result = await platform_roles_collection.find_one({"_id": result.inserted_id})
        
        result["_id"] = str(result["_id"])
        return result
    except Exception as e:
        logger.error(f"POST /roles/ - Error: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail="Internal server error")


@app.post("/roles/by-email/", response_model=PlatformRoleOut, status_code=status.HTTP_201_CREATED, tags=["Roles"])
async def create_role_by_email(payload: PlatformRoleCreateByEmail, current_user: dict = Depends(require_sales)):
    """Create or update a platform role by email (admin/sales)
    
    - Admin: Can create any role (admin, sales, user)
    - Sales: Can only create "user" roles
    
    This endpoint:
    1. Looks up the Firebase user by email to get their UID (if exists)
    2. Whitelists the email if not already whitelisted
    3. Creates/updates the user in MongoDB (if Firebase user exists)
    4. Creates/updates the role (uses email as temporary user_id if Firebase user doesn't exist)
    
    Note: If Firebase user doesn't exist, the role will be created with email as user_id.
    When the user logs in for the first time, the role will be migrated to their Firebase UID.
    """
    email = payload.email.lower().strip()
    user_role = current_user.get("role")
    logger.info(f"POST /roles/by-email/ - Creating/updating role for email {email} (requested by {user_role})")
    
    # Sales can only create "user" roles
    if user_role == PlatformRole.SALES.value and payload.role != PlatformRole.USER:
        logger.warning(f"POST /roles/by-email/ - Sales user attempted to create {payload.role.value} role, denied")
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Sales can only create users with 'user' role"
        )
    
    try:
        now = get_ist_now()
        firebase_user = None
        user_id = None
        
        # Step 1: Try to look up Firebase user by email
        try:
            firebase_user = auth.get_user_by_email(email)
            user_id = firebase_user.uid
            logger.info(f"Found Firebase user: {user_id} for email: {email}")
        except auth.UserNotFoundError:
            # Firebase user doesn't exist yet - use email as temporary user_id
            user_id = email
            logger.info(f"Firebase user not found for email: {email}. Will create role with email as temporary user_id.")
        except Exception as e:
            logger.error(f"Firebase lookup error: {str(e)}")
            raise HTTPException(status_code=500, detail=f"Error looking up user: {str(e)}")
        
        # Step 2: Whitelist the email if not already whitelisted
        existing_whitelist = await whitelist_collection.find_one({"email": email})
        if not existing_whitelist:
            whitelist_doc = {
                "email": email,
                "created_at": now,
                "created_by": current_user.get("user_id")
            }
            await whitelist_collection.insert_one(whitelist_doc)
            logger.info(f"Email {email} added to whitelist")
        
        # Step 3: Create/update user in MongoDB (only if Firebase user exists)
        if firebase_user:
            existing_user = await users_collection.find_one({"user_id": user_id})
            
            # Get name and photo_url from Firebase
            name = firebase_user.display_name or None
            photo_url = firebase_user.photo_url or None
            
            if existing_user:
                # Update existing user with name and photo_url
                update_data = {
                    "email": email,
                    "updated_at": now
                }
                if name:
                    update_data["name"] = name
                if photo_url:
                    update_data["photo_url"] = photo_url
                
                await users_collection.update_one(
                    {"user_id": user_id},
                    {"$set": update_data}
                )
                logger.info(f"Updated user {user_id} in MongoDB")
            else:
                # Create new user
                user_doc = {
                    "user_id": user_id,
                    "email": email,
                    "name": name,
                    "photo_url": photo_url,
                    "created_at": now,
                    "updated_at": now,
                    "login_count": 0
                }
                await users_collection.insert_one(user_doc)
                logger.info(f"Created user {user_id} in MongoDB")
        
        # Step 4: Create/update role
        # Check if role exists with current user_id or with email (for migration)
        existing_role = await platform_roles_collection.find_one({"user_id": user_id})
        if not existing_role and user_id != email:
            # Also check if role exists with email as user_id (for migration case)
            existing_role = await platform_roles_collection.find_one({"user_id": email})
            if existing_role:
                # Migrate role from email to actual user_id
                await platform_roles_collection.update_one(
                    {"user_id": email},
                    {"$set": {"user_id": user_id, "updated_at": now}}
                )
                result = await platform_roles_collection.find_one({"user_id": user_id})
                logger.info(f"Migrated role from email to user_id {user_id}")
        
        if existing_role:
            # Update existing role
            role_doc = {
                "user_id": user_id,
                "role": payload.role.value,
                "updated_at": now
            }
            role_doc["created_at"] = existing_role.get("created_at", now)
            await platform_roles_collection.update_one(
                {"user_id": user_id},
                {"$set": role_doc}
            )
            result = await platform_roles_collection.find_one({"user_id": user_id})
            logger.info(f"Updated role for user {user_id} to {payload.role.value}")
        else:
            # Create new role
            role_doc = {
                "user_id": user_id,
                "role": payload.role.value,
                "created_at": now,
                "updated_at": now
            }
            result = await platform_roles_collection.insert_one(role_doc)
            result = await platform_roles_collection.find_one({"_id": result.inserted_id})
            logger.info(f"Created role for user {user_id}: {payload.role.value}")
        
        result["_id"] = str(result["_id"])
        return result
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"POST /roles/by-email/ - Error: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail="Internal server error")


@app.get("/roles/{user_id}", response_model=PlatformRoleOut, tags=["Roles"])
async def get_role(user_id: str, current_user: dict = Depends(require_sales)):
    """Get user role (admin/sales)"""
    logger.info(f"GET /roles/{user_id} - Fetching role")
    
    try:
        role = await platform_roles_collection.find_one({"user_id": user_id})
        if not role:
            raise HTTPException(status_code=404, detail="Role not found")
        role["_id"] = str(role["_id"])
        return role
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"GET /roles/{user_id} - Error: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail="Internal server error")


@app.delete("/roles/{user_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["Roles"])
async def delete_role(user_id: str, current_user: dict = Depends(require_admin)):
    """Delete user role (admin only)"""
    logger.info(f"DELETE /roles/{user_id} - Deleting role")
    
    try:
        result = await platform_roles_collection.delete_one({"user_id": user_id})
        if result.deleted_count == 0:
            raise HTTPException(status_code=404, detail="Role not found")
        return JSONResponse(status_code=status.HTTP_204_NO_CONTENT, content=None)
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"DELETE /roles/{user_id} - Error: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail="Internal server error")


# -------------------------------------------------------------------
# Assignment Management Endpoints
# -------------------------------------------------------------------
@app.get("/assignments/", response_model=list[UserAgentAssignmentOut], tags=["Assignments"])
async def list_assignments(current_user: dict = Depends(require_sales)):
    """List all assignments (admin/sales)"""
    logger.info(f"GET /assignments/ - Listing all assignments")
    
    try:
        assignments = await user_agent_assignments_collection.find().sort("assigned_at", -1).to_list(1000)
        result = []
        for assignment in assignments:
            assignment["_id"] = str(assignment["_id"])
            assignment["agent_id"] = str(assignment["agent_id"])
            result.append(assignment)
        return result
    except Exception as e:
        logger.error(f"GET /assignments/ - Error: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail="Internal server error")


@app.post("/assignments/", response_model=UserAgentAssignmentOut, status_code=status.HTTP_201_CREATED, tags=["Assignments"])
async def create_assignment(payload: UserAgentAssignmentCreate, current_user: dict = Depends(require_sales)):
    """Assign agent to user (sales/admin)"""
    logger.info(f"POST /assignments/ - Assigning agent {payload.agent_id} to user {payload.user_id}")
    
    try:
        # Verify agent exists
        agent = await agents_collection.find_one({"_id": ObjectId(payload.agent_id)})
        if not agent:
            raise HTTPException(status_code=404, detail="Agent not found")
        
        # Check if assignment already exists (handle both ObjectId and string formats)
        agent_id_obj = ObjectId(payload.agent_id)
        existing = await user_agent_assignments_collection.find_one({
            "user_id": payload.user_id,
            "$or": [
                {"agent_id": agent_id_obj},
                {"agent_id": payload.agent_id}  # Also check string format for backward compatibility
            ]
        })
        if existing:
            raise HTTPException(status_code=400, detail="Assignment already exists")
        
        assignment_doc = {
            "user_id": payload.user_id,
            "agent_id": ObjectId(payload.agent_id),  # Store as ObjectId for proper querying
            "assigned_by": current_user.get("user_id"),
            "assigned_at": get_ist_now()
        }
        
        result = await user_agent_assignments_collection.insert_one(assignment_doc)
        created = await user_agent_assignments_collection.find_one({"_id": result.inserted_id})
        created["_id"] = str(created["_id"])
        created["agent_id"] = str(created["agent_id"])
        return created
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"POST /assignments/ - Error: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail="Internal server error")


@app.get("/assignments/{user_id}", response_model=list[UserAgentAssignmentOut], tags=["Assignments"])
async def get_user_assignments(user_id: str, current_user: dict = Depends(require_user)):
    """Get user assignments (admin/sales/user - users can only see their own)"""
    logger.info(f"GET /assignments/{user_id} - Fetching assignments")
    
    try:
        # Users can only see their own assignments
        if current_user.get("role") == PlatformRole.USER.value:
            if current_user.get("user_id") != user_id:
                raise HTTPException(status_code=403, detail="Access denied")
        
        assignments = await user_agent_assignments_collection.find({"user_id": user_id}).sort("assigned_at", -1).to_list(1000)
        result = []
        for assignment in assignments:
            assignment["_id"] = str(assignment["_id"])
            assignment["agent_id"] = str(assignment["agent_id"])
            result.append(assignment)
        return result
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"GET /assignments/{user_id} - Error: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail="Internal server error")


@app.delete("/assignments/{user_id}/{agent_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["Assignments"])
async def delete_assignment(user_id: str, agent_id: str, current_user: dict = Depends(require_sales)):
    """Remove assignment (sales/admin)"""
    logger.info(f"DELETE /assignments/{user_id}/{agent_id} - Removing assignment")
    
    try:
        # Handle both ObjectId and string formats for backward compatibility
        agent_id_obj = ObjectId(agent_id)
        result = await user_agent_assignments_collection.delete_one({
            "user_id": user_id,
            "$or": [
                {"agent_id": agent_id_obj},
                {"agent_id": agent_id}  # Also check string format for backward compatibility
            ]
        })
        if result.deleted_count == 0:
            raise HTTPException(status_code=404, detail="Assignment not found")
        return JSONResponse(status_code=status.HTTP_204_NO_CONTENT, content=None)
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"DELETE /assignments/{user_id}/{agent_id} - Error: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail="Internal server error")


# -------------------------------------------------------------------
# User Management Endpoints
# -------------------------------------------------------------------
@app.get("/users/", response_model=list[UserOut], tags=["Users"])
async def list_users(current_user: dict = Depends(require_sales)):
    """List all users (admin/sales)
    
    - Admin: Can see all users
    - Sales: Can only see users with "user" role
    """
    user_role = current_user.get("role")
    logger.info(f"GET /users/ - Listing users (requested by {user_role})")
    
    try:
        # Get all users first
        users = await users_collection.find().sort("created_at", -1).to_list(1000)
        result = []
        
        # If sales, filter to only users with "user" role
        if user_role == PlatformRole.SALES.value:
            logger.info("GET /users/ - Filtering to show only users with 'user' role for sales")
            # Get all user roles to filter
            user_ids = [user.get("user_id") for user in users]
            user_roles = await platform_roles_collection.find({
                "user_id": {"$in": user_ids},
                "role": PlatformRole.USER.value
            }).to_list(1000)
            allowed_user_ids = {role.get("user_id") for role in user_roles}
        
        for user in users:
            user_id = user.get("user_id")
            
            # Filter for sales: only include users with "user" role
            if user_role == PlatformRole.SALES.value:
                if user_id not in allowed_user_ids:
                    continue
            
            # Ensure photo_url and name are included (might be missing for old users)
            if "photo_url" not in user:
                user["photo_url"] = None
            if "name" not in user:
                user["name"] = None
            # Join with platform_roles to get role
            role_doc = await platform_roles_collection.find_one({"user_id": user_id})
            user["role"] = role_doc.get("role") if role_doc else None
            
            # Convert to UserOut model for proper serialization (handles _id -> id conversion)
            try:
                user_out = UserOut(**user)
                # Debug logging
                logger.debug(f"User {user.get('email')}: name={user_out.name}, photo_url={user_out.photo_url}")
                # Use model_dump for Pydantic v2, or dict for v1
                user_dict = user_out.model_dump(by_alias=True) if hasattr(user_out, 'model_dump') else user_out.dict(by_alias=True)
                result.append(user_dict)
            except Exception as e:
                logger.error(f"Error serializing user {user.get('email')}: {str(e)}")
                # Fallback: manually convert _id to id
                user["id"] = str(user["_id"])
                del user["_id"]
                result.append(user)
        return result
    except Exception as e:
        logger.error(f"GET /users/ - Error: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail="Internal server error")


@app.post("/users/{user_id}/refresh", response_model=UserOut, tags=["Users"])
async def refresh_user_data(user_id: str, current_user: dict = Depends(require_admin)):
    """Refresh user data from Firebase (admin only)"""
    logger.info(f"POST /users/{user_id}/refresh - Refreshing user data from Firebase")
    
    try:
        # Get user from MongoDB first
        user = await users_collection.find_one({"user_id": user_id})
        if not user:
            raise HTTPException(status_code=404, detail="User not found")
        
        # Fetch updated data from Firebase
        try:
            firebase_user = auth.get_user(user_id)
            name = firebase_user.display_name or None
            photo_url = firebase_user.photo_url or None
            
            # Update user in MongoDB
            update_data = {
                "updated_at": get_ist_now()
            }
            if name:
                update_data["name"] = name
            if photo_url:
                update_data["photo_url"] = photo_url
            
            await users_collection.update_one(
                {"user_id": user_id},
                {"$set": update_data}
            )
            
            # Fetch updated user
            user = await users_collection.find_one({"user_id": user_id})
            if "photo_url" not in user:
                user["photo_url"] = None
            if "name" not in user:
                user["name"] = None
            
            # Convert to UserOut model for proper serialization
            try:
                user_out = UserOut(**user)
                logger.info(f"POST /users/{user_id}/refresh - Successfully refreshed user data: name={user_out.name}, photo_url={user_out.photo_url}")
                return user_out.model_dump(by_alias=True) if hasattr(user_out, 'model_dump') else user_out.dict(by_alias=True)
            except Exception as e:
                logger.error(f"Error serializing user: {str(e)}")
                # Fallback: manually convert _id to id
                user["id"] = str(user["_id"])
                del user["_id"]
                return user
        except Exception as e:
            logger.error(f"POST /users/{user_id}/refresh - Error fetching from Firebase: {str(e)}")
            raise HTTPException(status_code=404, detail=f"User not found in Firebase: {str(e)}")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"POST /users/{user_id}/refresh - Error: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail="Internal server error")


@app.post("/users/refresh-all", tags=["Users"])
async def refresh_all_users_data(current_user: dict = Depends(require_admin)):
    """Refresh all users' data from Firebase (admin only)"""
    logger.info("POST /users/refresh-all - Refreshing all users data from Firebase")
    
    try:
        # Get all users from MongoDB
        users = await users_collection.find().to_list(1000)
        updated_count = 0
        failed_count = 0
        
        for user in users:
            user_id = user.get("user_id")
            if not user_id:
                continue
            
            try:
                # Fetch updated data from Firebase
                firebase_user = auth.get_user(user_id)
                name = firebase_user.display_name or None
                photo_url = firebase_user.photo_url or None
                
                # Update user in MongoDB
                update_data = {
                    "updated_at": get_ist_now()
                }
                if name:
                    update_data["name"] = name
                if photo_url:
                    update_data["photo_url"] = photo_url
                
                await users_collection.update_one(
                    {"user_id": user_id},
                    {"$set": update_data}
                )
                updated_count += 1
                logger.info(f"Refreshed user {user_id}: name={name is not None}, photo={photo_url is not None}")
            except Exception as e:
                failed_count += 1
                logger.warning(f"Failed to refresh user {user_id}: {str(e)}")
                continue
        
        return {
            "message": f"Refreshed {updated_count} users, {failed_count} failed",
            "updated": updated_count,
            "failed": failed_count
        }
    except Exception as e:
        logger.error(f"POST /users/refresh-all - Error: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail="Internal server error")


@app.get("/users/{user_id}", response_model=UserOut, tags=["Users"])
async def get_user(user_id: str, current_user: dict = Depends(require_admin)):
    """Get user details (admin only)"""
    logger.info(f"GET /users/{user_id} - Fetching user")
    
    try:
        user = await users_collection.find_one({"user_id": user_id})
        if not user:
            raise HTTPException(status_code=404, detail="User not found")
        # Ensure photo_url and name are included (might be missing for old users)
        if "photo_url" not in user:
            user["photo_url"] = None
        if "name" not in user:
            user["name"] = None
        # Join with platform_roles to get role
        role_doc = await platform_roles_collection.find_one({"user_id": user_id})
        user["role"] = role_doc.get("role") if role_doc else None
        
        # Convert to UserOut model for proper serialization
        try:
            user_out = UserOut(**user)
            return user_out.model_dump(by_alias=True) if hasattr(user_out, 'model_dump') else user_out.dict(by_alias=True)
        except Exception as e:
            logger.error(f"Error serializing user: {str(e)}")
            # Fallback: manually convert _id to id
            user["id"] = str(user["_id"])
            del user["_id"]
            return user
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"GET /users/{user_id} - Error: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail="Internal server error")


# -------------------------------------------------------------------
# Whitelist Management Endpoints
# -------------------------------------------------------------------
@app.get("/whitelist/", response_model=list[WhitelistEmailOut], tags=["Whitelist"])
async def list_whitelist_emails(current_user: dict = Depends(require_admin)):
    """List all whitelisted emails (admin only)"""
    logger.info(f"GET /whitelist/ - Listing all whitelisted emails")
    
    try:
        whitelist = await whitelist_collection.find().sort("created_at", -1).to_list(1000)
        result = []
        for entry in whitelist:
            entry["_id"] = str(entry["_id"])
            result.append(entry)
        return result
    except Exception as e:
        logger.error(f"GET /whitelist/ - Error: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail="Internal server error")


@app.post("/whitelist/", response_model=WhitelistEmailOut, status_code=status.HTTP_201_CREATED, tags=["Whitelist"])
async def add_whitelist_email(payload: WhitelistEmailCreate, current_user: dict = Depends(require_admin)):
    """Add email to whitelist (admin only)"""
    logger.info(f"POST /whitelist/ - Adding email to whitelist: {payload.email}")
    
    try:
        email = payload.email.lower().strip()
        
        # Validate email format
        if "@" not in email:
            raise HTTPException(status_code=400, detail="Invalid email format")
        
        # Check if already whitelisted
        existing = await whitelist_collection.find_one({"email": email})
        if existing:
            raise HTTPException(status_code=400, detail="Email already whitelisted")
        
        whitelist_doc = {
            "email": email,
            "created_at": get_ist_now(),
            "created_by": current_user.get("user_id")
        }
        
        result = await whitelist_collection.insert_one(whitelist_doc)
        created = await whitelist_collection.find_one({"_id": result.inserted_id})
        created["_id"] = str(created["_id"])
        
        logger.info(f"POST /whitelist/ - Email added to whitelist: {email}")
        return created
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"POST /whitelist/ - Error: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail="Internal server error")


@app.delete("/whitelist/{email}", status_code=status.HTTP_204_NO_CONTENT, tags=["Whitelist"])
async def remove_whitelist_email(email: str, current_user: dict = Depends(require_admin)):
    """Remove email from whitelist (admin only)"""
    logger.info(f"DELETE /whitelist/{email} - Removing email from whitelist")
    
    try:
        email = email.lower().strip()
        result = await whitelist_collection.delete_one({"email": email})
        if result.deleted_count == 0:
            raise HTTPException(status_code=404, detail="Email not found in whitelist")
        
        logger.info(f"DELETE /whitelist/{email} - Email removed from whitelist")
        return JSONResponse(status_code=status.HTTP_204_NO_CONTENT, content=None)
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"DELETE /whitelist/{email} - Error: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail="Internal server error")


@app.get("/login-attempts/", response_model=list[LoginAttemptOut], tags=["Login Attempts"])
async def list_login_attempts(
    email: Optional[str] = None,
    limit: int = 100,
    current_user: dict = Depends(require_admin)
):
    """List login attempts (admin only)"""
    logger.info(f"GET /login-attempts/ - Listing login attempts")
    
    try:
        query = {}
        if email:
            query["email"] = email.lower()
        
        attempts = await login_attempts_collection.find(query).sort("attempted_at", -1).limit(limit).to_list(limit)
        result = []
        for attempt in attempts:
            attempt["_id"] = str(attempt["_id"])
            result.append(attempt)
        return result
    except Exception as e:
        logger.error(f"GET /login-attempts/ - Error: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail="Internal server error")


@app.get("/", tags=["Health"])
async def root():
    logger.info("GET / - Root endpoint accessed")
    return {"message": "Acmevoice MongoDB backend connected successfully."}


# -------------------------------------------------------------------
# Startup and Shutdown Events
# -------------------------------------------------------------------
@app.on_event("startup")
async def startup_event():
    """Start background monitoring task on application startup."""
    logger.info("Application starting up...")
    await create_indexes()
    await start_monitoring()
    logger.info("Health monitoring service started")


@app.on_event("shutdown")
async def shutdown_event():
    """Stop background monitoring task on application shutdown."""
    logger.info("Application shutting down...")
    await stop_monitoring()
    logger.info("Health monitoring service stopped")


if __name__ == "__main__":
    uvicorn.run("main:app", host="0.0.0.0", port=8046, reload=True)
