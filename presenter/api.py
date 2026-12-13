import asyncio
import base64
import json
import re
import shutil
import tempfile
from datetime import datetime
from pathlib import Path

import httpx

from presenter.config import (
    PACKAGE_DIR,
    GITHUB_OWNER,
    GITHUB_REPO,
    GITHUB_BRANCH,
    GITHUB_PACKAGE_PATH,
    GITHUB_TOKEN,
    STATIC_DIR 
)
from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse

from presenter.events import event_manager
from presenter.hymn_repository import hymn_repository
from presenter.state_manager import state_manager
from presenter.sequence_repository import sequence_repository

router = APIRouter(prefix="/api")


SEQUENCE_FILENAME_PATTERN = re.compile(
    r"^seq(\d{4}-\d{2}-\d{2})_(\d{4})\.(json|jpg)$"
)


GITHUB_API_BASE = (
    f"https://api.github.com/repos/"
    f"{GITHUB_OWNER}/{GITHUB_REPO}"
)

#
# GitHub Helper functions
#
async def github_get(path: str):

    url = f"{GITHUB_API_BASE}/contents/{path}"

    headers = {
        "Accept": "application/vnd.github+json"
    }

    async with httpx.AsyncClient() as client:

        response = await client.get(
            url,
            headers=headers,
            params={
                "ref": GITHUB_BRANCH
            }
        )

    if response.status_code != 200:

        raise HTTPException(
            status_code=502,
            detail=(
                "GitHub request failed: "
                f"{response.status_code}"
            )
        )

    return response.json()


async def github_file_exists(path: str) -> bool:

    url = f"{GITHUB_API_BASE}/contents/{path}"

    headers = {
        "Accept": "application/vnd.github+json"
    }

    async with httpx.AsyncClient() as client:

        response = await client.get(
            url,
            headers=headers,
            params={
                "ref": GITHUB_BRANCH
            }
        )

    if response.status_code == 200:

        return True

    if response.status_code == 404:

        return False

    raise HTTPException(
        status_code=502,
        detail=(
            "GitHub request failed: "
            f"{response.status_code}"
        )
    )


async def github_put(
    path: str,
    content: str,
    message: str,
    is_base64: bool = False
):

    if not GITHUB_TOKEN:

        raise HTTPException(
            status_code=500,
            detail=(
                "MASSCAST_GITHUB_TOKEN is not "
                "configured on the Pi."
            )
        )

    url = f"{GITHUB_API_BASE}/contents/{path}"

    if is_base64:
        encoded = content.replace("\n", "")
    else:
        encoded = base64.b64encode(
            content.encode("utf-8")
        ).decode("ascii")

    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {GITHUB_TOKEN}",
        "Content-Type": "application/json"
    }

    body = {
        "message": message,
        "content": encoded,
        "branch": GITHUB_BRANCH
    }

    async with httpx.AsyncClient() as client:

        response = await client.put(
            url,
            headers=headers,
            json=body
        )

    if response.status_code not in (200, 201):

        raise HTTPException(
            status_code=502,
            detail=(
                "GitHub upload failed: "
                f"{response.status_code}"
            )
        )

    return response.json()


async def github_delete(
    path: str,
    sha: str,
    message: str
):

    if not GITHUB_TOKEN:

        raise HTTPException(
            status_code=500,
            detail=(
                "MASSCAST_GITHUB_TOKEN is not "
                "configured on the Pi."
            )
        )

    url = f"{GITHUB_API_BASE}/contents/{path}"

    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {GITHUB_TOKEN}",
        "Content-Type": "application/json"
    }

    body = {
        "message": message,
        "sha": sha,
        "branch": GITHUB_BRANCH
    }

    async with httpx.AsyncClient() as client:

        response = await client.request(
            "DELETE",
            url,
            headers=headers,
            json=body
        )

    if response.status_code != 200:

        raise HTTPException(
            status_code=502,
            detail=(
                "GitHub delete failed: "
                f"{response.status_code}"
            )
        )

#
# API Endpoints
#

@router.get("/state")
async def get_state():
    return state_manager.get_state().to_dict()


@router.get("/sequence")
async def get_sequence():
    """
    Return the currently loaded sequence together with the
    index of the item currently being displayed.
    """

    sequence = sequence_repository.load()

    state = state_manager.state

    currentItemIndex = state.currentItemIndex

    if currentItemIndex < 0 or currentItemIndex >= len(sequence):

        currentItemIndex = -1

    return {

        "items": sequence,

        "currentItemIndex": currentItemIndex

    }


@router.get("/slide")
async def get_slide():
    """
    Return the currently selected slide.
    """

    sequence = sequence_repository.load()

    if not sequence:

        raise HTTPException(
            status_code=404,
            detail="Sequence is empty."
        )

    state = state_manager.state

    if state.currentItemIndex >= len(sequence):
        state.currentItemIndex = len(sequence) - 1

    item = sequence[state.currentItemIndex]

    # Check for sequence-specific holding image
    holding_image = "/static/images/holding.jpg"
    sequence_path = state_manager.get_current_sequence() 
    #sequence_path = PACKAGE_DIR / state_manager.get_current_sequence() 

    print(f"Current item: {holding_image}")
    orig_name = sequence_path
    expected_jpg = orig_name.replace(".json", ".jpg").replace("seq", "holding")
    print(f"Checking for {expected_jpg} holding image from {sequence_path}")

    
    if orig_name:
        try:                    
                print(f"Expected holding image: {STATIC_DIR / 'images' / expected_jpg}")
                if (STATIC_DIR / "images" / expected_jpg).exists():
                    holding_image = "/static/images/" + expected_jpg
                    print(f"Found holding image: {holding_image}")
        except Exception:
            pass

    print(f"Current item recheck: {holding_image}")

    # Inline response
    if item["type"] == "response":

        # If we're between presentation items, show the holding image.
        if state.holdingScreen:

            return {

                "holding": True,

                "image": holding_image,

                "title": item["title"],

                "currentSlideIndex": 0,

                "slides": [
                    {
                        "label": "1",
                        "kind": "response",
                        "text": item["text"]
                    }
                ]
            }

        # Otherwise display the response text.
        return {

            "holding": False,

            "title": item["title"],

            "currentSlideIndex": 0,

            "slides": [
                {
                    "label": "1",
                    "kind": "response",
                    "text": item["text"]
                }
            ],

            "label": "1",

            "kind": "response",

            "text": item["text"],

            "slideCount": 1
        }

    # Markdown hymn
    filename = item["file"]

    folder = item["folder"]

    try:

        hymn = hymn_repository.load(
            filename,
            folder
        )

    except FileNotFoundError:

        raise HTTPException(
            status_code=404,
            detail=(
                "Hymn not found: "
                f"{folder}/{filename}"
            )
        )

    if hymn.slide_count() == 0:

        raise HTTPException(
            status_code=500,
            detail="Hymn contains no slides."
        )

    if state.currentSlideIndex >= hymn.slide_count():
        state.currentSlideIndex = hymn.slide_count() - 1

    slide = hymn.slides[state.currentSlideIndex]


    # Even while the holding screen is displayed, return the
    # complete controller state so the controller can continue
    # to render the hymn title, verse buttons and active verse.
    if state.holdingScreen:
        return {

            "holding": True,

            "image": holding_image,

            "title": hymn.title,

            "currentSlideIndex": state.currentSlideIndex,

            "slides": [
                {
                    "label": s.label,
                    "kind": s.kind,
                    "text": s.text
                }
                for s in hymn.slides
            ]
        }

    return {
        "holding": False,
        "title": hymn.title,
        "currentSlideIndex": state.currentSlideIndex,
        "slides": [
        {
            "label": slide.label,
            "kind": slide.kind,
            "text": slide.text
        }
        for slide in hymn.slides
        ],
        "label": slide.label,
        "kind": slide.kind,
        "text": slide.text,
        "slideCount": hymn.slide_count()
        
    }

@router.post("/slide/{index}")
async def select_slide(index: int):
    """
    Select a slide directly.
    """

    item = sequence_repository.load()[
    state_manager.state.currentItemIndex
]

    # Responses have only one slide.
    if item["type"] == "response":

        state_manager.set_slide(0)

        await event_manager.broadcast()

        return state_manager.state.to_dict()

    hymn = hymn_repository.load(item["file"], item["folder"]) 

    if index < 0:
        index = 0

    if index >= hymn.slide_count():
        index = hymn.slide_count() - 1

    state_manager.set_slide(index)
    state_manager.hide_holding()
    
    await event_manager.broadcast()

    return state_manager.state.to_dict()

@router.post("/next")
async def next_slide():

    state_manager.next_slide()

    await event_manager.broadcast()

    return state_manager.get_state().to_dict()


@router.post("/previous")
async def previous_slide():

    state_manager.previous_slide()

    await event_manager.broadcast()

    return state_manager.get_state().to_dict()

@router.post("/nextItem")
async def next_item():
    """
    Advance to the next hymn/response.
    """

    sequence = sequence_repository.load()

    state = state_manager.state

    if state.currentItemIndex < len(sequence) - 1:
        state_manager.next_item()

    await event_manager.broadcast()

    return state.to_dict()


@router.post("/previousItem")
async def previous_item():
    """
    Return to the previous hymn/response.
    """

    state_manager.previous_item()

    await event_manager.broadcast()

    return state_manager.state.to_dict()

@router.get("/events")
async def events():

    async def stream():

        async for message in event_manager.subscribe():
            yield f"data: {message}\n\n"

    return StreamingResponse(
        stream(),
        media_type="text/event-stream"
    )

@router.post("/holding")
async def holding():

    state_manager.show_holding()

    await event_manager.broadcast()

    return state_manager.state.to_dict()

@router.post("/hideHolding")
async def hide_holding():

    state_manager.hide_holding()

    await event_manager.broadcast()

    return state_manager.state.to_dict()











# Assumed to exist already in your project (adjust names to match yours):
#   router, state_manager, event_manager, github_get,
#   GITHUB_PACKAGE_PATH, SEQUENCE_FILENAME_PATTERN, PACKAGE_DIR, STATIC_DIR,
#   GITHUB_TOKEN, GITHUB_API_BASE, GITHUB_BRANCH
# These three must be IMPORTED from the same place github_put gets them,
# not redefined in this file.


# Reusable scratch folder. Wiped at the start and end of every run.
TEMP_DIR = Path(tempfile.gettempdir()) / "mass_package_download"

HYMN_FILENAME_PATTERN = re.compile(r"^hymn_.*\.json$")

# Stops two overlapping /download calls from sharing the temp folder
# or committing at the same time.
_download_lock = asyncio.Lock()


# ----------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------

def _api_headers() -> dict:
    # IMPORTANT: this must send the SAME credentials your existing
    # github_get / github_put use. If those build their headers differently
    # (different variable, "token" prefix, loaded later from .env, ...),
    # copy that here.
    if not GITHUB_TOKEN:
        raise HTTPException(
            status_code=500,
            detail="MASSCAST_GITHUB_TOKEN is not configured on the Pi.",
        )
    # Same scheme as github_put.
    return {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {GITHUB_TOKEN}",
        "Content-Type": "application/json",
    }


async def _git(client: httpx.AsyncClient, method: str, endpoint: str, body=None):
    """One call to the GitHub Git Data API for the configured repo."""
    # GITHUB_API_BASE is the same repo URL github_put uses
    # (https://api.github.com/repos/<owner>/<repo>).
    url = f"{GITHUB_API_BASE}{endpoint}"
    response = await client.request(
        method, url, headers=_api_headers(), json=body
    )
    response.raise_for_status()
    return response.json()


def _blob_entry(path: str, sha: str | None) -> dict:
    """
    A tree entry.
      sha = existing blob sha -> file exists at `path` (copy / move target)
      sha = None              -> file at `path` is deleted
    """
    return {"path": path, "mode": "100644", "type": "blob", "sha": sha}


def _image_name_for(sequence_name: str) -> str:
    return sequence_name.replace(".json", ".jpg").replace("seq", "holding")


async def _fetch_to_file(client, semaphore, url, sha: str, dest: Path):
    """
    Download one file into the temp folder.

    First choice is the raw download_url (not a REST API call). If that
    fails (e.g. raw.githubusercontent.com 404s on names containing
    characters like a comma, which GitHub returns as %2C), fall back to
    the Git blob API using the file's sha. The sha does not depend on the
    filename, so special characters can't break it. That costs 1 REST
    call, but only for the files that need it.
    """
    async with semaphore:
        try:
            if not url:
                raise httpx.HTTPError("no download_url")
            # No auth header here, same as your original image download.
            response = await client.get(url)
            response.raise_for_status()
        except httpx.HTTPError as exc:
            print(f"Raw download failed for {dest.name} ({exc}); using blob API")
            blob_url = f"{GITHUB_API_BASE}/git/blobs/{sha}"
            headers = {
                **_api_headers(),
                "Accept": "application/vnd.github.raw+json",
            }
            response = await client.get(blob_url, headers=headers)
            response.raise_for_status()

        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(response.content)


async def _commit_tree_entries(client, entries: list, message: str) -> bool:
    """
    Push every entry in ONE commit using 5 API calls:
      1. get branch ref
      2. get head commit (to find its tree)
      3. create tree
      4. create commit
      5. update branch ref
    Returns False (and makes no commit) if the tree ends up unchanged.
    """
    ref = await _git(client, "GET", f"/git/ref/heads/{GITHUB_BRANCH}")
    head_sha = ref["object"]["sha"]

    head_commit = await _git(client, "GET", f"/git/commits/{head_sha}")
    base_tree_sha = head_commit["tree"]["sha"]

    new_tree = await _git(
        client,
        "POST",
        "/git/trees",
        {"base_tree": base_tree_sha, "tree": entries},
    )

    # Nothing actually changed (e.g. hymns already archived with the same
    # content and nothing expired), so skip the commit.
    if new_tree["sha"] == base_tree_sha:
        return False

    commit = await _git(
        client,
        "POST",
        "/git/commits",
        {
            "message": message,
            "tree": new_tree["sha"],
            "parents": [head_sha],
        },
    )

    await _git(
        client,
        "PATCH",
        f"/git/refs/heads/{GITHUB_BRANCH}",
        {"sha": commit["sha"]},
    )

    return True


# ----------------------------------------------------------------------
# Endpoint
# ----------------------------------------------------------------------

@router.post("/download")
async def download_package():
    async with _download_lock:
        try:
            return await _download_package()
        finally:
            shutil.rmtree(TEMP_DIR, ignore_errors=True)


async def _download_package():

    #
    # 1. Get the current Pi time and reset the temp folder.
    #
    now = datetime.now()

    shutil.rmtree(TEMP_DIR, ignore_errors=True)
    TEMP_DIR.mkdir(parents=True, exist_ok=True)

    #
    # 2. Ask GitHub for the package directory (1 API call).
    #    The listing contains name, path, blob sha and download_url
    #    for every file, which is everything we need.
    #
    package_files = await github_get(GITHUB_PACKAGE_PATH)

    files_by_name = {f.get("name", ""): f for f in package_files}

    sequence_files = []

    for file in package_files:

        name = file.get("name", "")
        match = SEQUENCE_FILENAME_PATTERN.match(name)

        if not match:
            continue

        mass_datetime = datetime.strptime(
            f"{match.group(1)}_{match.group(2)}",
            "%Y-%m-%d_%H%M",
        )

        sequence_files.append(
            {
                "name": name,
                "path": file["path"],
                "sha": file["sha"],
                "download_url": file.get("download_url"),
                "datetime": mass_datetime,
            }
        )

    expired = [i for i in sequence_files if i["datetime"] < now]
    future = [i for i in sequence_files if i["datetime"] >= now]

    selected = min(future, key=lambda i: i["datetime"]) if future else None

    #
    # 3. Everything that will go into the single commit.
    #
    tree_entries = []

    #
    # 4. Expired packages: move JSON into Archive, delete the image.
    #    Existing blobs are re-used by sha, so no content is downloaded
    #    or uploaded. Images are NOT added to Archive.
    #
    for item in expired:

        tree_entries.append(
            _blob_entry(
                f"{GITHUB_PACKAGE_PATH}/Archive/{item['name']}",
                item["sha"],
            )
        )
        tree_entries.append(_blob_entry(item["path"], None))

        image_file = files_by_name.get(_image_name_for(item["name"]))

        if image_file:
            tree_entries.append(_blob_entry(image_file["path"], None))

    #
    # 5. Local work (only if there is a future package to install).
    #
    hymn_files = [
        f for f in package_files
        if HYMN_FILENAME_PATTERN.match(f.get("name", ""))
    ]

    if selected:

        # ---- 5a. Pull everything into the temp folder ----------------
        selected_image_name = _image_name_for(selected["name"])
        selected_image_file = files_by_name.get(selected_image_name)

        semaphore = asyncio.Semaphore(10)

        # (download_url, blob sha, destination)
        downloads = [
            (
                selected["download_url"],
                selected["sha"],
                TEMP_DIR / selected["name"],
            )
        ]

        if selected_image_file:
            downloads.append(
                (
                    selected_image_file.get("download_url"),
                    selected_image_file["sha"],
                    TEMP_DIR / selected_image_name,
                )
            )

        for hymn_file in hymn_files:
            downloads.append(
                (
                    hymn_file.get("download_url"),
                    hymn_file["sha"],
                    TEMP_DIR / "hymns" / hymn_file["name"],
                )
            )

        try:
            async with httpx.AsyncClient(timeout=60) as client:
                await asyncio.gather(
                    *[
                        _fetch_to_file(client, semaphore, url, sha, dest)
                        for url, sha, dest in downloads
                    ]
                )
        except httpx.HTTPError as exc:
            raise HTTPException(
                status_code=502,
                detail=f"Failed to download files from GitHub: {exc}",
            )

        # ---- 5b. Selected package ------------------------------------
        package = json.loads(
            (TEMP_DIR / selected["name"]).read_text(encoding="utf-8")
        )

        state_manager.set_current_sequence(selected["name"])
        print(
            f"Selected package {selected['name']} after download: "
            f"{state_manager.get_current_sequence()}"
        )

        # ---- 5c. Selected image -> static/images ---------------------
        temp_image = TEMP_DIR / selected_image_name

        if temp_image.exists():
            image_dir = STATIC_DIR / "images"
            image_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(temp_image, image_dir / selected_image_name)
            print(f"Successfully installed {selected_image_name}")

        # ---- 5d. Hymns -> markdown files, and queue GitHub archive ---
        for hymn_file in hymn_files:

            hymn_name = hymn_file["name"]

            hymn = json.loads(
                (TEMP_DIR / "hymns" / hymn_name).read_text(encoding="utf-8")
            )

            lyrics = hymn.get("lyrics")
            folder = hymn.get("folder")

            if lyrics is None or not folder:
                continue

            lyrics = lyrics.replace("\\n", "\n")

            md_filename = hymn.get("file") or (
                hymn_name.removeprefix("hymn_")
                .removeprefix(folder + "_")
                .removesuffix(".json")
                + ".md"
            )

            md_path = PACKAGE_DIR / "items" / folder / md_filename
            md_path.parent.mkdir(parents=True, exist_ok=True)
            md_path.write_text(lyrics, encoding="utf-8")

            # Copy into Hymn_Archive. Re-using the blob sha means no upload,
            # and an existing archived file with the same name is simply
            # overwritten (no versioning).
            tree_entries.append(
                _blob_entry(
                    f"{GITHUB_PACKAGE_PATH}/Hymn_Archive/{hymn_name}",
                    hymn_file["sha"],
                )
            )

            # Uncomment when published to the main server, to MOVE the
            # hymn instead of copying it:
            # tree_entries.append(_blob_entry(hymn_file["path"], None))

        # ---- 5e. Install sequence.json -------------------------------
        (PACKAGE_DIR / "sequence.json").write_text(
            json.dumps(package, indent=4, ensure_ascii=False),
            encoding="utf-8",
        )

        # ---- 5f. Reset presentation state ----------------------------
        state_manager.state.currentItemIndex = 0
        state_manager.state.currentSlideIndex = 0
        state_manager.state.holdingScreen = True

        await event_manager.broadcast()

    #
    # 6. ONE commit for all GitHub changes.
    #    A failure here must not undo the local install above, so it is
    #    reported rather than raised. Next run will simply retry.
    #
    committed = False
    commit_error = None

    if tree_entries:
        try:
            async with httpx.AsyncClient(timeout=60) as client:
                committed = await _commit_tree_entries(
                    client,
                    tree_entries,
                    f"Mass package sync {now:%Y-%m-%d %H:%M}",
                )
        except httpx.HTTPError as exc:
            commit_error = str(exc)
            print(f"GitHub commit failed: {commit_error}")

    #
    # 7. Respond.
    #
    if not selected:
        raise HTTPException(
            status_code=404,
            detail="No future Mass package is available on GitHub.",
        )

    return {
        "success": True,
        "package": selected["name"],
        "massDate": package.get("massDate"),
        "massTime": package.get("massTime"),
        "archived": [item["name"] for item in expired],
        "githubCommitted": committed,
        "githubError": commit_error,
    }