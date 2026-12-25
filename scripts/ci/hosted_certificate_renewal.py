"""Same-environment managed certificate maintenance under the existing operator lease.

No new DNS records, TLS trust bypass, alternate certificate, cloud role, source,
recipient or relay activation. Only force a CNAME managed-certificate update when
a verified public TLS certificate is actually within its renewal interval.
"""
from datetime import datetime, timedelta, timezone
import time

from hosted_certificate_status import due, expiry
from hosted_operator_policy import APP_API, PERMANENT_HOSTS, selected_host
from onboarding_window import Lease, Window, utc


def require(condition):
    if not condition:
        raise ValueError("Exact hosted certificate or renewal custody is not verified.")


class Renewal:
    def __init__(self, model, *, inspect, read, put, report, tls=expiry,
                 now=lambda: datetime.now(timezone.utc), sleep=time.sleep):
        self.model, self.inspect, self.read, self.put, self.report = model, inspect, read, put, report
        self.tls, self.now, self.sleep = tls, now, sleep
        self.alias = PERMANENT_HOSTS[model.stage]

    def certificate(self):
        app = self.read(self.model.app_id, APP_API)
        require(app.get("id", "").lower() == self.model.app_id.lower())
        ingress = app["properties"]["configuration"]["ingress"]
        require(selected_host(ingress, self.model) == self.alias)
        binding, = [item for item in ingress["customDomains"] if item["name"].casefold() == self.alias]
        certificate_id = binding["certificateId"]  # validated by selected_host
        cert = self.read(certificate_id, APP_API)
        require(cert.get("id", "").lower() == certificate_id.lower())
        p = cert["properties"]
        require(p.get("subjectName", "").casefold() == self.alias and p.get("domainControlValidation") == "CNAME"
                and p.get("provisioningState") in ("Succeeded", "Pending", "Updating"))
        tags = cert.get("tags") or {}
        require(isinstance(tags, dict) and all(isinstance(k, str) and isinstance(v, str) for k,v in tags.items()))
        return certificate_id, p["provisioningState"], tags

    def plan(self):
        before = self.inspect()
        require(Window.stopped(before) and before.native_verified and Lease.from_tags(before.tags) is None)
        require(self.certificate()[1] == "Succeeded")
        old = self.tls(self.alias)
        if not due(old, self.now()):
            self.report({"status": "certificate-not-due", "runtimeStarted": False,
                         "expiresUtc": old.strftime("%Y-%m-%dT%H:%M:%SZ")})
            return None
        return old

    def renew(self, lease, old):
        current = self.inspect()
        require(Window.own(current, lease) and current.power == "Running" and current.native_verified)
        certificate_id, state, tags = self.certificate()
        require(state == "Succeeded")
        confirmed = self.tls(self.alias)
        if confirmed > old and not due(confirmed, self.now()):
            self.report({"status": "certificate-already-renewed", "expiresUtc": confirmed.strftime("%Y-%m-%dT%H:%M:%SZ")})
            return
        require(confirmed == old and due(confirmed, self.now())
                and utc(self.now()) + timedelta(minutes=2) < lease.deadline)
        # Re-submit only the existing exact managed certificate configuration
        # as documented by Azure. Do not delete, replace the binding, or retry
        # an ambiguous response. Expiry readback, not acceptance, proves renewal.
        body = {"location": "westus2", "properties": {"subjectName": self.alias, "domainControlValidation": "CNAME"},
                "tags": tags}
        require(self.put(certificate_id, APP_API, body) in (200, 201, 202))
        for _ in range(120):
            if utc(self.now()) + timedelta(seconds=45) >= lease.deadline:
                break
            current = self.inspect()
            require(Window.own(current, lease) and current.power == "Running" and current.native_verified)
            actual_id, state, _ = self.certificate()
            require(actual_id.lower() == certificate_id.lower())
            try:
                fresh = self.tls(self.alias)
                if state == "Succeeded" and fresh > old and not due(fresh, self.now()):
                    self.report({"status": "certificate-renewed", "previousExpiryUtc": old.strftime("%Y-%m-%dT%H:%M:%SZ"),
                                 "expiresUtc": fresh.strftime("%Y-%m-%dT%H:%M:%SZ")})
                    return
            except (OSError, ValueError):
                pass
            self.sleep(10)
        self.report({"status": "certificate-renewal-unconfirmed", "stopRequired": True})
        raise ValueError("New TLS certificate expiry was not independently verified.")
