"""
Background monitoring service for agent health checks.
"""
import asyncio
import logging
import os
from datetime import datetime, timezone, timedelta
from typing import Optional

from schema import AgentStatus
from health_checker import check_agent_links, DEFAULT_TIMEOUT
from notifier import broadcaster

logger = logging.getLogger(__name__)

# -------------------------------------------------------------------
# Timezone Configuration - Indian Standard Time (IST)
# -------------------------------------------------------------------
IST = timezone(timedelta(hours=5, minutes=30))

def get_ist_now():
    """Get current datetime in Indian Standard Time (IST)"""
    return datetime.now(IST)

# Configuration from environment variables
HEALTH_CHECK_INTERVAL = int(os.getenv("HEALTH_CHECK_INTERVAL", "900"))  # 15 minutes default
HEALTH_CHECK_TIMEOUT = float(os.getenv("HEALTH_CHECK_TIMEOUT", str(DEFAULT_TIMEOUT)))
CONSECUTIVE_FAILURE_THRESHOLD = int(os.getenv("CONSECUTIVE_FAILURE_THRESHOLD", "3"))

# Global variables
monitoring_task: Optional[asyncio.Task] = None
agents_collection = None


def initialize_monitor(collection):
    """Initialize the monitor with the agents collection."""
    global agents_collection
    agents_collection = collection


def serialize_agent(agent):
    """Serialize agent for broadcasting."""
    if not agent:
        return None
    agent["_id"] = str(agent["_id"])
    return agent


async def check_and_update_agent(agent):
    """
    Check a single agent's health and update status if needed.
    
    Args:
        agent: Agent document from MongoDB
    """
    agent_id = agent["_id"]
    agent_name = agent.get("name", "Unknown")
    current_status = agent.get("status")
    
    # Skip agents in Maintenance mode (manual override)
    if current_status == AgentStatus.MAINTENANCE.value:
        logger.debug(f"Skipping health check for {agent_name} (Maintenance mode)")
        return
    
    frontend_link = agent.get("frontend_link")
    backend_link = agent.get("backend_link")
    
    # Skip if no links to check
    if not frontend_link and not backend_link:
        logger.debug(f"Skipping health check for {agent_name} (no links)")
        return
    
    # Perform health check
    try:
        is_healthy, error_msg = await check_agent_links(
            frontend_link, 
            backend_link, 
            HEALTH_CHECK_TIMEOUT
        )
        
        # Get current consecutive failures count
        consecutive_failures = agent.get("consecutive_failures", 0)
        previous_status = current_status
        
        # Prepare update data
        update_data = {
            "last_health_check": get_ist_now(),
            "last_health_status": is_healthy,
            "updated_at": get_ist_now()
        }
        
        if is_healthy:
            # Health check passed
            logger.info(f"Agent {agent_name} health check PASSED - Resetting consecutive failures")
            update_data["consecutive_failures"] = 0
            update_data["last_error_message"] = None  # Clear error message on success
            
            # If agent was down, recover to Active
            if previous_status == AgentStatus.DOWN.value:
                update_data["status"] = AgentStatus.ACTIVE.value
                logger.info(f"Agent {agent_name} RECOVERED from Down to Active status")
                
                # Update in database
                await agents_collection.update_one(
                    {"_id": agent_id},
                    {"$set": update_data}
                )
                logger.info(f"Agent {agent_name} status updated in database: Down -> Active")
                
                # Broadcast status change
                updated_agent = await agents_collection.find_one({"_id": agent_id})
                if updated_agent:
                    logger.info(f"Broadcasting agent_updated event for {agent_name}")
                    asyncio.create_task(
                        broadcaster.broadcast("agent_updated", serialize_agent(updated_agent))
                    )
            else:
                # Just update tracking fields
                logger.debug(f"Agent {agent_name} is healthy, updating tracking fields only")
                await agents_collection.update_one(
                    {"_id": agent_id},
                    {"$set": update_data}
                )
                # Broadcast update for real-time health check info
                updated_agent = await agents_collection.find_one({"_id": agent_id})
                if updated_agent:
                    asyncio.create_task(
                        broadcaster.broadcast("agent_updated", serialize_agent(updated_agent))
                    )
                
        else:
            # Health check failed
            new_failures = consecutive_failures + 1
            update_data["consecutive_failures"] = new_failures
            update_data["last_error_message"] = error_msg  # Store error message
            
            logger.warning(
                f"Agent {agent_name} health check failed (attempt {new_failures}/{CONSECUTIVE_FAILURE_THRESHOLD}): {error_msg}"
            )
            
            # If we've reached the threshold, mark as Down
            if new_failures >= CONSECUTIVE_FAILURE_THRESHOLD:
                # Always update to Down if threshold reached, regardless of current status
                # (except Maintenance which is manually set and should not be auto-updated)
                if previous_status != AgentStatus.DOWN.value:
                    update_data["status"] = AgentStatus.DOWN.value
                    logger.warning(f"Agent {agent_name} AUTO-UPDATED to Down after {new_failures} consecutive failures (threshold: {CONSECUTIVE_FAILURE_THRESHOLD})")
                    
                    # Update in database
                    await agents_collection.update_one(
                        {"_id": agent_id},
                        {"$set": update_data}
                    )
                    logger.info(f"Agent {agent_name} status updated in database: {previous_status} -> Down")
                    
                    # Broadcast status change to update frontend and KPI in real-time
                    updated_agent = await agents_collection.find_one({"_id": agent_id})
                    if updated_agent:
                        logger.info(f"Broadcasting agent_updated event for {agent_name} (status changed to Down) - KPI will update automatically")
                        asyncio.create_task(
                            broadcaster.broadcast("agent_updated", serialize_agent(updated_agent))
                        )
                else:
                    # Already down, just update tracking
                    logger.debug(f"Agent {agent_name} is already Down, updating tracking fields (failures: {new_failures})")
                    await agents_collection.update_one(
                        {"_id": agent_id},
                        {"$set": update_data}
                    )
                    # Broadcast update for real-time health check info
                    updated_agent = await agents_collection.find_one({"_id": agent_id})
                    if updated_agent:
                        asyncio.create_task(
                            broadcaster.broadcast("agent_updated", serialize_agent(updated_agent))
                        )
            else:
                # Not at threshold yet, just update tracking
                logger.debug(f"Agent {agent_name} health check failed ({new_failures}/{CONSECUTIVE_FAILURE_THRESHOLD} failures), updating tracking only")
                await agents_collection.update_one(
                    {"_id": agent_id},
                    {"$set": update_data}
                )
                # Broadcast update for real-time health check info (consecutive failures, error messages)
                updated_agent = await agents_collection.find_one({"_id": agent_id})
                if updated_agent:
                    asyncio.create_task(
                        broadcaster.broadcast("agent_updated", serialize_agent(updated_agent))
                    )
                
    except Exception as e:
        logger.error(f"Error checking agent {agent_name}: {str(e)}", exc_info=True)


async def monitor_agents():
    """
    Main monitoring loop that checks all agents periodically.
    """
    logger.info("Starting health monitoring service")
    logger.info(f"Configuration: Interval={HEALTH_CHECK_INTERVAL}s, Timeout={HEALTH_CHECK_TIMEOUT}s, Threshold={CONSECUTIVE_FAILURE_THRESHOLD}")
    
    while True:
        try:
            # Fetch all agents (exclude Maintenance status)
            query = {"status": {"$ne": AgentStatus.MAINTENANCE.value}}
            agents = await agents_collection.find(query).to_list(1000)
            
            logger.info(f"Checking health for {len(agents)} agents")
            
            # Check each agent
            for agent in agents:
                try:
                    await check_and_update_agent(agent)
                except Exception as e:
                    logger.error(f"Error processing agent {agent.get('name', 'Unknown')}: {str(e)}", exc_info=True)
                    # Continue with next agent
                    continue
            
            logger.info(f"Completed health check cycle. Next check in {HEALTH_CHECK_INTERVAL} seconds")
            
        except Exception as e:
            logger.error(f"Error in monitoring loop: {str(e)}", exc_info=True)
        
        # Wait for next interval
        await asyncio.sleep(HEALTH_CHECK_INTERVAL)


async def start_monitoring():
    """Start the background monitoring task."""
    global monitoring_task
    
    if monitoring_task is None or monitoring_task.done():
        logger.info("Starting background monitoring task")
        monitoring_task = asyncio.create_task(monitor_agents())
    else:
        logger.warning("Monitoring task already running")


async def stop_monitoring():
    """Stop the background monitoring task."""
    global monitoring_task
    
    if monitoring_task and not monitoring_task.done():
        logger.info("Stopping background monitoring task")
        monitoring_task.cancel()
        try:
            await monitoring_task
        except asyncio.CancelledError:
            pass
        monitoring_task = None

