"""Fixed read-only binary source package path for the dedicated TEST host."""
from email.utils import formatdate
import http.client
import re

from package_native_health import MAX_TOTAL, require, verify


def key(source,package_digest):
    require(isinstance(source,str) and re.fullmatch(r"[a-f0-9]{40}",source)
            and isinstance(package_digest,str) and re.fullmatch(r"[a-f0-9]{64}",package_digest))
    return "/routing-edge-handoffs/native-health-packages/"+source+"/"+package_digest+".tar.gz"


class PackageReader:
    """Existing storage-role token; no PUT, delete, list or native execution."""
    def __init__(self,token,connect=http.client.HTTPSConnection):
        require(isinstance(token,str) and bool(token))
        self.token=token;self.connect=connect

    def headers(self):
        return {"Authorization":"Bearer "+self.token,"x-ms-version":"2021-12-02","x-ms-date":formatdate(usegmt=True)}

    def get(self,source,package_digest):
        conn=self.connect("intellimanstdtest.blob.core.windows.net",timeout=25)
        try:
            conn.request("GET",key(source,package_digest),headers=self.headers())
            with conn.getresponse() as response:
                if response.status==404 and response.getheader("x-ms-error-code")=="BlobNotFound":return None
                require(response.status==200)
                body=response.read(MAX_TOTAL+1)
                verify(body,source,package_digest)
                return body
        finally:conn.close()
