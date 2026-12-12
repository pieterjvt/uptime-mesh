import asyncio
import logging
import smtplib
import ssl
from email.message import EmailMessage

import httpx

from .config import Config
from .database import event
from .monitor import revision
from .status import monitor_status

logger = logging.getLogger("uvicorn.mesh")


def send_email(channel, message):
    mail = EmailMessage()
    mail["Subject"] = f"uptime-mesh: {message['name']} is {message['status']}"
    mail["From"] = channel["sender"]
    mail["To"] = channel["recipient"]
    mail.set_content(
        f"{message['name']} changed to {message['status']}.\n"
        f"Reported by {message['node_id']}."
    )
    context = ssl.create_default_context()
    if channel["smtp_security"] == "ssl":
        connection = smtplib.SMTP_SSL(
            channel["smtp_host"], channel["smtp_port"], timeout=10, context=context
        )
    else:
        connection = smtplib.SMTP(
            channel["smtp_host"], channel["smtp_port"], timeout=10
        )
    with connection as smtp:
        if channel["smtp_security"] == "starttls":
            smtp.starttls(context=context)
        if channel["username"]:
            smtp.login(channel["username"], channel["password"])
        smtp.send_message(mail)


async def send_telegram(client, channel, message):
    states = {"up": "Recovered", "partial": "Partial outage", "down": "Down"}
    text = (
        f"[{states[message['status']].upper()}] {message['name']} (reported by {message['node_id']})"
    )
    url = f"https://api.telegram.org/bot{channel['bot_token']}/sendMessage"
    async with asyncio.timeout(5):
        response = await client.post(
            url, json={"chat_id": channel["chat_id"], "text": text[:4096]}
        )
        response.raise_for_status()
        if not response.json().get("ok"):
            raise ValueError("Telegram could not send the message")


async def notify(client, channel, message):
    try:
        if channel["type"] == "email":
            await asyncio.to_thread(send_email, channel, message)
        elif channel["type"] == "telegram":
            await send_telegram(client, channel, message)
        else:
            async with asyncio.timeout(5):
                response = await client.post(channel["url"], json=message)
                response.raise_for_status()
    except (
        OSError,
        smtplib.SMTPException,
        httpx.HTTPError,
        httpx.InvalidURL,
        TimeoutError,
        ValueError,
    ) as exc:
        logger.warning(
            "Notification failed: channel=%s error=%s",
            channel["id"],
            type(exc).__name__,
        )


async def incident_loop(client, database, settings, cluster):
    unknown = set()
    while True:
        if cluster.is_leader:
            for monitor in settings.get("monitors"):
                result = monitor_status(database, monitor, cluster.nodes)
                current = result["status"]
                if current == "unknown":
                    if monitor["id"] not in unknown:
                        unknown.add(monitor["id"])
                        for measurement in result["measurements"]:
                            if not measurement["fresh"]:
                                logger.warning(
                                    "Measurement unavailable: monitor=%s node=%s age=%s",
                                    monitor["id"],
                                    measurement["node_id"],
                                    measurement["age"],
                                )
                    continue

                if monitor["id"] in unknown:
                    unknown.remove(monitor["id"])
                    logger.info(
                        "Measurements restored: monitor=%s",
                        monitor["id"],
                    )

                fingerprint = revision(monitor)
                previous = database.latest(
                    "incident", monitor["id"], revision=fingerprint
                )
                old_status = previous["status"] if previous else "up"
                if current == old_status:
                    continue
                if not cluster.is_leader:
                    break
                incident = event(
                    "incident",
                    monitor["id"],
                    Config.NODE_ID,
                    name=monitor["name"],
                    status=current,
                    revision=fingerprint,
                )
                database.add_events([incident])
                logger.info(
                    "Monitor status changed: monitor=%s status=%s",
                    monitor["id"],
                    current,
                )
                await asyncio.gather(
                    *(
                        notify(client, channel, incident)
                        for channel in settings.get("notifications")
                    )
                )
        await asyncio.sleep(1)
