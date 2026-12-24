"""
Health checker module for monitoring agent links.
"""
import httpx
import logging
from typing import Tuple, Optional

logger = logging.getLogger(__name__)

# Default timeout for health checks (10 seconds)
DEFAULT_TIMEOUT = 10.0


async def check_url_health(url: str, timeout: float = DEFAULT_TIMEOUT) -> Tuple[bool, Optional[str]]:
    """
    Check if a URL is healthy.
    
    Args:
        url: The URL to check
        timeout: Request timeout in seconds
        
    Returns:
        Tuple of (is_healthy: bool, error_message: Optional[str])
        - is_healthy: True if URL responds with 200-299 status code
        - error_message: Error description if unhealthy, None if healthy
    """
    logger.debug(f"Health check starting for URL: {url} (timeout: {timeout}s)")
    
    try:
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
            response = await client.get(url)
            
            # Check if status code is in 200-299 range
            if 200 <= response.status_code < 300:
                logger.info(f"Health check PASSED for {url}: Status {response.status_code}")
                return True, None
            else:
                error_msg = f"HTTP {response.status_code}"
                logger.warning(f"Health check FAILED for {url}: {error_msg}")
                return False, error_msg
                
    except httpx.TimeoutException:
        error_msg = f"Request timeout after {timeout}s"
        logger.warning(f"Health check FAILED for {url}: {error_msg}")
        return False, error_msg
    except httpx.ConnectError:
        error_msg = "Connection refused"
        logger.warning(f"Health check FAILED for {url}: {error_msg}")
        return False, error_msg
    except httpx.NetworkError as e:
        error_msg = f"Network error: {str(e)}"
        logger.warning(f"Health check FAILED for {url}: {error_msg}")
        return False, error_msg
    except Exception as e:
        error_msg = f"Unexpected error: {str(e)}"
        logger.error(f"Health check ERROR for {url}: {error_msg}", exc_info=True)
        return False, error_msg


async def check_agent_links(frontend_link: Optional[str], backend_link: Optional[str], timeout: float = DEFAULT_TIMEOUT) -> Tuple[bool, Optional[str]]:
    """
    Check both frontend and backend links for an agent.
    
    Args:
        frontend_link: Optional frontend URL
        backend_link: Optional backend URL
        timeout: Request timeout in seconds
        
    Returns:
        Tuple of (is_healthy: bool, error_message: Optional[str])
        - is_healthy: True if all present links are healthy
        - error_message: Error description if any link fails, None if all healthy
    """
    links_to_check = []
    if frontend_link:
        links_to_check.append(("frontend", frontend_link))
    if backend_link:
        links_to_check.append(("backend", backend_link))
    
    if not links_to_check:
        logger.debug("No links to check for agent, considering healthy")
        return True, None
    
    logger.info(f"Checking {len(links_to_check)} link(s) for agent: {[lt[0] for lt in links_to_check]}")
    
    # Check all links
    results = []
    for link_type, url in links_to_check:
        logger.debug(f"Checking {link_type} link: {url}")
        is_healthy, error_msg = await check_url_health(url, timeout)
        results.append((link_type, is_healthy, error_msg))
        if is_healthy:
            logger.info(f"{link_type.capitalize()} link check PASSED: {url}")
        else:
            logger.warning(f"{link_type.capitalize()} link check FAILED: {url} - {error_msg}")
    
    # If any link fails, the agent is down
    for link_type, is_healthy, error_msg in results:
        if not is_healthy:
            logger.warning(f"Agent health check FAILED: {link_type} link failed: {error_msg}")
            return False, f"{link_type} link failed: {error_msg}"
    
    # All links are healthy
    logger.info(f"Agent health check PASSED: All {len(links_to_check)} link(s) are healthy")
    return True, None

