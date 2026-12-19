"""In-process HTTP workload. Each replay creates isolated service instances."""
import asyncio
from typing import Literal

import httpx
from fastapi import FastAPI, Response
from pydantic import BaseModel


class Scenario(BaseModel):
    scenario: Literal["pool","memory","redis","healthy"]


async def replay(scenario):
    catalog = {
        "pool": ("payment-service","a82f91c","maximumPoolSize changed from 50 to 5"),
        "memory": ("order-service","deaf220","memory limit changed from 512Mi to 128Mi"),
        "redis": ("inventory-service","cebe998","Redis port changed from 6379 to 6380"),
        "healthy": ("payment-service","a4729fc","baseline configuration"),
    }
    name, commit, diff = catalog[scenario]
    events = [f"INFO deployment {name} suspected_commit={commit}", "INFO "+diff]
    backend, gateway = FastAPI(), FastAPI()
    capacity = 5 if scenario == "pool" else 50
    slots = asyncio.Semaphore(capacity)

    @backend.get("/work")
    async def work(request_id: int):
        if scenario == "redis":
            message = "RedisConnectionException: Connection refused on port 6380"
        elif scenario == "memory" and request_id % 3 == 0:
            message = "OOMKilled working set 192Mi exceeds memory limit 128Mi"
        elif slots.locked():
            message = f"active connections: {capacity}/{capacity} HikariPool-1 timeout"
        else:
            async with slots:
                await asyncio.sleep(.05)
                return Response(status_code=200)
        events.append(f"ERROR request={request_id} {name} {message}")
        return Response(status_code=503)

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=backend),base_url="http://backend") as upstream:
        @gateway.get("/checkout")
        async def checkout(request_id:int):
            reply = await upstream.get("/work", params={"request_id":request_id})
            return Response(status_code=reply.status_code)

        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=gateway),base_url="http://gateway") as client:
            replies = await asyncio.gather(*(client.get(f"/checkout?request_id={i}") for i in range(12)))
    failures = sum(r.status_code >= 500 for r in replies)
    events.append(f"INFO checkout returned HTTP 503 on {failures}/12 requests" if failures else "INFO checkout healthy")
    return {"service":name, "failed":failures, "total":len(replies), "raw":"\n".join(events)}
