from fastapi import Depends, HTTPException, status, Header
from typing import Optional
from auth import verify_firebase_token
from schema import PlatformRole
import logging

logger = logging.getLogger(__name__)

# Database dependency will be injected from main.py
_db_instance = None

def set_db_instance(db):
    """Set the database instance for auth middleware"""
    global _db_instance
    _db_instance = db


async def get_current_user(
    authorization: Optional[str] = Header(None)
) -> dict:
    """
    Dependency to get current authenticated user from Firebase token
    
    Args:
        authorization: Authorization header containing "Bearer <token>"
        db: MongoDB database instance (injected)
        
    Returns:
        Dictionary with user_id, email, and role
        
    Raises:
        HTTPException: If token is missing or invalid
    """
    if not authorization:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authorization header missing"
        )
    
    try:
        # Extract token from "Bearer <token>"
        scheme, token = authorization.split()
        if scheme.lower() != "bearer":
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid authorization scheme"
            )
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authorization header format"
        )
    
    try:
        # Verify Firebase token
        decoded_token = verify_firebase_token(token)
        user_id = decoded_token.get("uid")
        email = decoded_token.get("email", "")
        
        # Fetch user role from database
        if _db_instance is None:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Database not initialized"
            )
        role_doc = await _db_instance.platform_roles.find_one({"user_id": user_id})
        role = role_doc.get("role") if role_doc else None
        
        if not role:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="User role not found. Please contact administrator."
            )
        
        return {
            "user_id": user_id,
            "email": email,
            "role": role
        }
    except HTTPException:
        raise
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(e)
        )
    except Exception as e:
        logger.error(f"Error getting current user: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Internal server error"
        )


async def require_admin(
    current_user: dict = Depends(get_current_user)
) -> dict:
    """Dependency to require admin role"""
    if current_user.get("role") != PlatformRole.ADMIN.value:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin access required"
        )
    return current_user


async def require_sales(
    current_user: dict = Depends(get_current_user)
) -> dict:
    """Dependency to require sales or admin role"""
    role = current_user.get("role")
    if role not in [PlatformRole.ADMIN.value, PlatformRole.SALES.value]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Sales or admin access required"
        )
    return current_user


async def require_user(
    current_user: dict = Depends(get_current_user)
) -> dict:
    """Dependency to require any authenticated user"""
    return current_user

