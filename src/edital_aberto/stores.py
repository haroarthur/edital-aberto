"""Where the scheduled run keeps files between machines: a folder of this computer, a Hugging Face bucket or dataset."""
import shutil
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory


class Folder:
    def __init__(self, root):
        self.root = Path(root)

    def list(self, prefix=""):
        return {path.relative_to(self.root).as_posix() for path in self.root.rglob("*")
                if path.is_file() and path.relative_to(self.root).as_posix().startswith(prefix)}

    def download(self, pairs):
        for key, path in pairs:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(self.root / key, path)

    def upload(self, pairs):
        for path, key in pairs:
            target = self.root / key
            target.parent.mkdir(parents=True, exist_ok=True)
            partial = target.with_name(target.name + ".part")
            shutil.copyfile(path, partial)
            partial.replace(target)

    def delete(self, keys):
        for key in keys:
            (self.root / key).unlink()
            for parent in PurePosixPath(key).parents[:-1]:
                if not any((self.root / parent).iterdir()):
                    (self.root / parent).rmdir()


class Bucket:
    """A bucket has no versions: what is replaced or deleted stops counting against the space at once."""

    def __init__(self, api, name, *, private):
        self.api, self.name = api, name
        api.create_bucket(name, private=private, exist_ok=True)

    def list(self, prefix=""):
        return {item.path for item in self.api.list_bucket_tree(self.name, prefix=prefix, recursive=True)
                if item.type == "file" and item.path.startswith(prefix)}

    def download(self, pairs):
        if pairs:
            self.api.download_bucket_files(self.name, [(key, str(path)) for key, path in pairs], raise_on_missing_files=True)

    def upload(self, pairs):
        if pairs:
            self.api.batch_bucket_files(self.name, add=[(str(path), key) for path, key in pairs])

    def delete(self, keys):
        if keys:
            self.api.batch_bucket_files(self.name, delete=list(keys))


class Dataset:
    """A dataset keeps every version, so it takes only new files, a day in one commit."""

    def __init__(self, api, name):
        self.api, self.name = api, name
        api.create_repo(name, repo_type="dataset", private=False, exist_ok=True)

    def list(self, prefix=""):
        return {path for path in self.api.list_repo_files(self.name, repo_type="dataset") if path.startswith(prefix)}

    def download(self, pairs):
        for key, path in pairs:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            # A local folder keeps one copy on disk, where the library's cache would keep a second.
            with TemporaryDirectory(dir=Path(path).parent) as folder:
                Path(self.api.hf_hub_download(self.name, key, repo_type="dataset", local_dir=folder)).replace(path)

    def upload(self, pairs):
        from huggingface_hub import CommitOperationAdd

        if pairs:
            self.api.create_commit(self.name, [CommitOperationAdd(key, str(path)) for path, key in pairs],
                                   repo_type="dataset", commit_message=f"Acrescenta {pairs[0][1]}")


def open_stores(where):
    """The record, the published tables with their address, the private state and the private originals."""
    if not where.startswith("hf:"):
        root = Path(where).resolve()
        return (Folder(root / "record"), Folder(root / "public"), str(root / "public"),
                Folder(root / "state"), Folder(root / "originals"))
    from huggingface_hub import HfApi

    api, owner = HfApi(), where.removeprefix("hf:")
    public = f"{owner}/edital-aberto-publico"
    return (Dataset(api, f"{owner}/edital-aberto"), Bucket(api, public, private=False),
            f"{api.endpoint}/buckets/{public}/resolve",
            Bucket(api, f"{owner}/edital-aberto-estado", private=True),
            Bucket(api, f"{owner}/edital-aberto-originais", private=True))
