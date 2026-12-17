from hashlib import sha256
from tempfile import NamedTemporaryFile


class PrivateStorage:
    def __init__(self, root):
        self.root = root

    def put(self, stream, limit=20 * 1024**2):
        digest = sha256()
        size = 0
        with NamedTemporaryFile(dir=self.root, delete=False) as temp:
            path = self.root / temp.name
            try:
                while block := stream.read(1024 * 1024):
                    size += len(block)
                    if size > limit:
                        raise ValueError("File exceeds size limit")
                    digest.update(block)
                    temp.write(block)
                temp.close()
                key = digest.hexdigest()
                path.replace(self.root / key)
                return key
            finally:
                path.unlink(missing_ok=True)

    def verified(self, key):
        path = self.root / key
        with path.open("rb") as source:
            if sha256(source.read()).hexdigest() != key:
                raise ValueError("Source hash mismatch")
        return path
