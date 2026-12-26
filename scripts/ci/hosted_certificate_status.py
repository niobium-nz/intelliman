"""Public TLS-only expiry metadata, never an HTTP request or a runtime wake."""
from datetime import datetime, timezone, timedelta
import json
import os
import socket
import ssl

from hosted_operator_policy import canonical_host

RENEWAL_DAYS = 45


def expiry(host):
    if not canonical_host(host):
        raise ValueError("Unrecognized hosted operator hostname.")
    context = ssl.create_default_context()
    with socket.create_connection((host, 443), timeout=12) as connection:
        with context.wrap_socket(connection, server_hostname=host) as secure:
            value = secure.getpeercert().get("notAfter")
            if not isinstance(value, str):
                raise ValueError("TLS certificate expiry unavailable.")
            return datetime.fromtimestamp(ssl.cert_time_to_seconds(value), timezone.utc)


def due(value, now):
    if value.tzinfo is None or now.tzinfo is None:
        raise ValueError("Certificate time is not verified.")
    return value <= now + timedelta(days=RENEWAL_DAYS)


def observe(stage, host, *, reader=expiry, now=lambda: datetime.now(timezone.utc)):
    if stage not in ("TEST", "PROD"):
        raise ValueError("Unexpected operator environment.")
    try:
        if not canonical_host(host):
            raise ValueError("Configured certificate hostname is missing or malformed.")
        value = reader(host)
        current = now()
        status = "renewal-due" if due(value, current) else "valid"
        return {"environment": stage, "status": status, "expiresUtc": value.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "daysRemaining": max(0, (value-current).days), "runtimeStarted": False}
    except (ValueError, OSError, ssl.SSLError, TypeError, AttributeError):
        return {"environment": stage, "status": "certificate-unconfirmed", "expiresUtc": None,
                "daysRemaining": None, "runtimeStarted": False}


def main():
    result = [observe(os.environ["STAGE"], os.environ.get("ONBOARDING_STABLE_HOSTNAME"))]
    print(json.dumps(result, sort_keys=True))
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as out:
        out.write("## Hosted operator certificate status\n\nTLS-only metadata (no HTTP request, Azure credentials or app start).\n\n")
        for row in result:
            out.write(f'- {row["environment"]}: {row["status"]}; expiry {row["expiresUtc"] or "unconfirmed"}\n')
            if row["status"] == "renewal-due":
                out.write('  - Use the bounded `renew-certificate` operator workflow; PROD keeps native review.\n')
        out.write("\n")
    for row in result:
        if row["status"] == "renewal-due":
            print(f'::warning::{row["environment"]} hosted operator certificate reaches its renewal window.')


if __name__ == "__main__":
    main()
