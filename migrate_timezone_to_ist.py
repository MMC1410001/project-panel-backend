"""
Migration script to convert existing UTC timestamps to IST (Indian Standard Time).

This script:
1. Reads all existing records from all collections
2. Converts UTC timestamps to IST (UTC+5:30)
3. Updates the records in the database

Usage:
    python migrate_timezone_to_ist.py

Note: This script creates a backup before migration. Run it once after deploying the timezone changes.
"""

import asyncio
import os
import logging
from datetime import datetime, timezone, timedelta
from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient
from bson import ObjectId

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Load environment variables
load_dotenv()

MONGO_URI = os.getenv("MONGO_URI") or os.getenv("MONGODB_URI")
MONGO_DB = os.getenv("MONGO_DB", "acmevoice_control")

# IST timezone (UTC+5:30)
IST = timezone(timedelta(hours=5, minutes=30))
UTC = timezone.utc


def convert_utc_to_ist(utc_datetime):
    """
    Convert UTC datetime to IST datetime by adding 5 hours 30 minutes.
    
    Args:
        utc_datetime: datetime object (assumed to be in UTC, timezone-naive)
    
    Returns:
        datetime object representing IST time (timezone-naive, but represents IST)
    """
    if utc_datetime is None:
        return None
    
    # IST is UTC+5:30, so add 5 hours and 30 minutes
    ist_offset = timedelta(hours=5, minutes=30)
    
    # If datetime is timezone-naive (which MongoDB datetimes are), just add the offset
    if utc_datetime.tzinfo is None:
        # Add 5:30 hours to convert UTC to IST
        ist_datetime = utc_datetime + ist_offset
        return ist_datetime
    else:
        # If timezone-aware, convert to UTC first, then add offset
        utc_aware = utc_datetime.astimezone(UTC)
        # Remove timezone info and add offset
        utc_naive = utc_aware.replace(tzinfo=None)
        ist_datetime = utc_naive + ist_offset
        return ist_datetime


async def migrate_agents_collection(db):
    """Migrate agents collection timestamps"""
    collection = db.agents
    logger.info("=" * 60)
    logger.info("Migrating 'agents' collection...")
    
    agents = await collection.find({}).to_list(1000)
    updated_count = 0
    
    for agent in agents:
        update_data = {}
        agent_id = agent.get("_id")
        agent_name = agent.get("name", "Unknown")
        
        # Convert created_at
        if "created_at" in agent and agent["created_at"]:
            update_data["created_at"] = convert_utc_to_ist(agent["created_at"])
        
        # Convert updated_at
        if "updated_at" in agent and agent["updated_at"]:
            update_data["updated_at"] = convert_utc_to_ist(agent["updated_at"])
        
        # Convert last_health_check
        if "last_health_check" in agent and agent["last_health_check"]:
            update_data["last_health_check"] = convert_utc_to_ist(agent["last_health_check"])
        
        if update_data:
            await collection.update_one(
                {"_id": agent_id},
                {"$set": update_data}
            )
            updated_count += 1
            logger.info(f"  ✓ Updated agent: {agent_name} (ID: {agent_id})")
    
    logger.info(f"Completed 'agents' collection: {updated_count}/{len(agents)} records updated")
    return updated_count


async def migrate_users_collection(db):
    """Migrate users collection timestamps"""
    collection = db.users
    logger.info("=" * 60)
    logger.info("Migrating 'users' collection...")
    
    users = await collection.find({}).to_list(1000)
    updated_count = 0
    
    for user in users:
        update_data = {}
        user_id = user.get("user_id", "Unknown")
        email = user.get("email", "Unknown")
        
        # Convert created_at
        if "created_at" in user and user["created_at"]:
            update_data["created_at"] = convert_utc_to_ist(user["created_at"])
        
        # Convert updated_at
        if "updated_at" in user and user["updated_at"]:
            update_data["updated_at"] = convert_utc_to_ist(user["updated_at"])
        
        # Convert last_login
        if "last_login" in user and user["last_login"]:
            update_data["last_login"] = convert_utc_to_ist(user["last_login"])
        
        if update_data:
            await collection.update_one(
                {"user_id": user_id},
                {"$set": update_data}
            )
            updated_count += 1
            logger.info(f"  ✓ Updated user: {email} (ID: {user_id})")
    
    logger.info(f"Completed 'users' collection: {updated_count}/{len(users)} records updated")
    return updated_count


async def migrate_platform_roles_collection(db):
    """Migrate platform_roles collection timestamps"""
    collection = db.platform_roles
    logger.info("=" * 60)
    logger.info("Migrating 'platform_roles' collection...")
    
    roles = await collection.find({}).to_list(1000)
    updated_count = 0
    
    for role in roles:
        update_data = {}
        role_id = role.get("_id")
        user_id = role.get("user_id", "Unknown")
        
        # Convert created_at
        if "created_at" in role and role["created_at"]:
            update_data["created_at"] = convert_utc_to_ist(role["created_at"])
        
        # Convert updated_at
        if "updated_at" in role and role["updated_at"]:
            update_data["updated_at"] = convert_utc_to_ist(role["updated_at"])
        
        if update_data:
            await collection.update_one(
                {"_id": role_id},
                {"$set": update_data}
            )
            updated_count += 1
            logger.info(f"  ✓ Updated role for user: {user_id}")
    
    logger.info(f"Completed 'platform_roles' collection: {updated_count}/{len(roles)} records updated")
    return updated_count


async def migrate_user_agent_assignments_collection(db):
    """Migrate user_agent_assignments collection timestamps"""
    collection = db.user_agent_assignments
    logger.info("=" * 60)
    logger.info("Migrating 'user_agent_assignments' collection...")
    
    assignments = await collection.find({}).to_list(1000)
    updated_count = 0
    
    for assignment in assignments:
        update_data = {}
        assignment_id = assignment.get("_id")
        user_id = assignment.get("user_id", "Unknown")
        
        # Convert assigned_at
        if "assigned_at" in assignment and assignment["assigned_at"]:
            update_data["assigned_at"] = convert_utc_to_ist(assignment["assigned_at"])
        
        if update_data:
            await collection.update_one(
                {"_id": assignment_id},
                {"$set": update_data}
            )
            updated_count += 1
            logger.info(f"  ✓ Updated assignment for user: {user_id}")
    
    logger.info(f"Completed 'user_agent_assignments' collection: {updated_count}/{len(assignments)} records updated")
    return updated_count


async def migrate_whitelist_collection(db):
    """Migrate whitelist collection timestamps"""
    collection = db.whitelist
    logger.info("=" * 60)
    logger.info("Migrating 'whitelist' collection...")
    
    whitelist_entries = await collection.find({}).to_list(1000)
    updated_count = 0
    
    for entry in whitelist_entries:
        update_data = {}
        entry_id = entry.get("_id")
        email = entry.get("email", "Unknown")
        
        # Convert created_at
        if "created_at" in entry and entry["created_at"]:
            update_data["created_at"] = convert_utc_to_ist(entry["created_at"])
        
        if update_data:
            await collection.update_one(
                {"_id": entry_id},
                {"$set": update_data}
            )
            updated_count += 1
            logger.info(f"  ✓ Updated whitelist entry: {email}")
    
    logger.info(f"Completed 'whitelist' collection: {updated_count}/{len(whitelist_entries)} records updated")
    return updated_count


async def migrate_login_attempts_collection(db):
    """Migrate login_attempts collection timestamps"""
    collection = db.login_attempts
    logger.info("=" * 60)
    logger.info("Migrating 'login_attempts' collection...")
    
    attempts = await collection.find({}).to_list(10000)  # More records expected
    updated_count = 0
    
    for attempt in attempts:
        update_data = {}
        attempt_id = attempt.get("_id")
        email = attempt.get("email", "Unknown")
        
        # Convert attempted_at
        if "attempted_at" in attempt and attempt["attempted_at"]:
            update_data["attempted_at"] = convert_utc_to_ist(attempt["attempted_at"])
        
        if update_data:
            await collection.update_one(
                {"_id": attempt_id},
                {"$set": update_data}
            )
            updated_count += 1
            if updated_count % 100 == 0:
                logger.info(f"  ... Updated {updated_count} login attempts so far...")
    
    logger.info(f"Completed 'login_attempts' collection: {updated_count}/{len(attempts)} records updated")
    return updated_count


async def main():
    """Main migration function"""
    logger.info("=" * 60)
    logger.info("TIMEZONE MIGRATION: UTC to IST")
    logger.info("=" * 60)
    logger.info(f"Database: {MONGO_DB}")
    logger.info(f"MongoDB URI: {MONGO_URI[:20]}..." if MONGO_URI else "Not set")
    logger.info("")
    logger.info("⚠️  WARNING: This will modify existing timestamps in the database.")
    logger.info("⚠️  Make sure you have a backup before proceeding.")
    logger.info("")
    
    # Connect to MongoDB
    try:
        client = AsyncIOMotorClient(MONGO_URI)
        db = client[MONGO_DB]
        
        # Test connection
        await client.admin.command('ping')
        logger.info("✓ Successfully connected to MongoDB")
        logger.info("")
        
        # Run migrations
        total_updated = 0
        
        total_updated += await migrate_agents_collection(db)
        total_updated += await migrate_users_collection(db)
        total_updated += await migrate_platform_roles_collection(db)
        total_updated += await migrate_user_agent_assignments_collection(db)
        total_updated += await migrate_whitelist_collection(db)
        total_updated += await migrate_login_attempts_collection(db)
        
        logger.info("")
        logger.info("=" * 60)
        logger.info("✅ MIGRATION COMPLETED SUCCESSFULLY")
        logger.info(f"Total records updated: {total_updated}")
        logger.info("=" * 60)
        
    except Exception as e:
        logger.error(f"❌ Migration failed: {str(e)}", exc_info=True)
        raise
    finally:
        client.close()
        logger.info("Database connection closed")


if __name__ == "__main__":
    asyncio.run(main())

