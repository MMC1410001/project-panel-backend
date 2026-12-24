"""
Script to setup admin user by:
1. Adding email to whitelist
2. Assigning admin role to user (if user exists in Firebase)
3. Creating user record in MongoDB (if needed)

Usage:
    python setup_admin_user.py <email> [firebase_user_id]

If firebase_user_id is not provided, the script will try to find the user by email in Firebase.
If user doesn't exist in Firebase yet, the email will be whitelisted and you can assign the role after first login.
"""

import asyncio
import sys
import os
from datetime import datetime, timezone, timedelta
from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient
from firebase_admin import auth
from auth import initialize_firebase
from schema import PlatformRole
import logging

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

# Load environment variables
load_dotenv()

MONGO_URI = os.getenv("MONGO_URI") or os.getenv("MONGODB_URI")
MONGO_DB = os.getenv("MONGO_DB", "acmevoice_control")


async def setup_admin_user(email: str, firebase_user_id: str = None):
    """
    Setup admin user by:
    1. Adding email to whitelist
    2. Getting or creating user in MongoDB
    3. Assigning admin role
    """
    # Initialize Firebase Admin SDK
    try:
        initialize_firebase()
        logger.info("Firebase Admin SDK initialized")
    except Exception as e:
        logger.error(f"Failed to initialize Firebase Admin SDK: {str(e)}")
        raise
    
    # Connect to MongoDB
    client = AsyncIOMotorClient(MONGO_URI)
    db = client[MONGO_DB]
    whitelist_collection = db.whitelist
    users_collection = db.users
    platform_roles_collection = db.platform_roles
    
    email_lower = email.lower().strip()
    now = get_ist_now()
    
    try:
        # Step 1: Add email to whitelist
        logger.info(f"Step 1: Adding email to whitelist: {email_lower}")
        existing_whitelist = await whitelist_collection.find_one({"email": email_lower})
        
        if existing_whitelist:
            logger.info(f"Email {email_lower} is already whitelisted")
        else:
            whitelist_doc = {
                "email": email_lower,
                "created_at": now,
                "created_by": "setup_admin_user.py"
            }
            await whitelist_collection.insert_one(whitelist_doc)
            logger.info(f"✅ Email {email_lower} added to whitelist")
        
        # Step 2: Get Firebase user_id
        if not firebase_user_id:
            logger.info(f"Step 2: Looking up user in Firebase by email: {email_lower}")
            try:
                firebase_user = auth.get_user_by_email(email_lower)
                firebase_user_id = firebase_user.uid
                logger.info(f"✅ Found Firebase user: {firebase_user_id}")
            except auth.UserNotFoundError:
                logger.warning(f"⚠️  User not found in Firebase with email {email_lower}")
                logger.info("The email has been whitelisted. The user can now login.")
                logger.info("After the user logs in once, run this script again with the firebase_user_id to assign admin role.")
                logger.info("Or use the API endpoint: POST /roles/ with the user_id after first login.")
                return
            except Exception as e:
                logger.error(f"Error looking up Firebase user: {str(e)}")
                raise
        else:
            logger.info(f"Step 2: Using provided Firebase user_id: {firebase_user_id}")
            # Verify the user exists in Firebase
            try:
                firebase_user = auth.get_user(firebase_user_id)
                logger.info(f"✅ Verified Firebase user: {firebase_user_id} (email: {firebase_user.email})")
            except Exception as e:
                logger.error(f"Error verifying Firebase user: {str(e)}")
                raise
        
        # Step 3: Create or update user in MongoDB
        logger.info(f"Step 3: Creating/updating user in MongoDB: {firebase_user_id}")
        existing_user = await users_collection.find_one({"user_id": firebase_user_id})
        
        if existing_user:
            await users_collection.update_one(
                {"user_id": firebase_user_id},
                {
                    "$set": {
                        "email": email_lower,
                        "updated_at": now
                    }
                }
            )
            logger.info(f"✅ Updated user record in MongoDB")
        else:
            user_doc = {
                "user_id": firebase_user_id,
                "email": email_lower,
                "name": None,
                "created_at": now,
                "updated_at": now,
                "last_login": None,
                "login_count": 0
            }
            await users_collection.insert_one(user_doc)
            logger.info(f"✅ Created user record in MongoDB")
        
        # Step 4: Assign admin role
        logger.info(f"Step 4: Assigning admin role to user: {firebase_user_id}")
        existing_role = await platform_roles_collection.find_one({"user_id": firebase_user_id})
        
        if existing_role:
            await platform_roles_collection.update_one(
                {"user_id": firebase_user_id},
                {
                    "$set": {
                        "role": PlatformRole.ADMIN.value,
                        "updated_at": now
                    }
                }
            )
            logger.info(f"✅ Updated role to admin for user {firebase_user_id}")
        else:
            role_doc = {
                "user_id": firebase_user_id,
                "role": PlatformRole.ADMIN.value,
                "created_at": now,
                "updated_at": now
            }
            await platform_roles_collection.insert_one(role_doc)
            logger.info(f"✅ Assigned admin role to user {firebase_user_id}")
        
        logger.info("=" * 60)
        logger.info("✅ SUCCESS! Admin user setup complete:")
        logger.info(f"   Email: {email_lower}")
        logger.info(f"   Firebase User ID: {firebase_user_id}")
        logger.info(f"   Role: {PlatformRole.ADMIN.value}")
        logger.info("=" * 60)
        
    except Exception as e:
        logger.error(f"Error setting up admin user: {str(e)}", exc_info=True)
        raise
    finally:
        client.close()


async def main():
    if len(sys.argv) < 2:
        print("Usage: python setup_admin_user.py <email> [firebase_user_id]")
        print("\nExample:")
        print("  python setup_admin_user.py user@example.com")
        print("  python setup_admin_user.py user@example.com <firebase_uid>")
        sys.exit(1)
    
    email = sys.argv[1]
    firebase_user_id = sys.argv[2] if len(sys.argv) > 2 else None
    
    await setup_admin_user(email, firebase_user_id)


if __name__ == "__main__":
    asyncio.run(main())

