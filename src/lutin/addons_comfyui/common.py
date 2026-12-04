"""Constants and shared state of the ComfyUI add-on: identifier, folder and model tables, download and detection state."""

import re
import threading
from .. import app_context as _context

IDENT = "comfyui"
EXTENSIONS = (".safetensors", ".ckpt", ".pt", ".pth", ".gguf", ".bin", ".sft")
FOLDERS_MODELS = (
    "checkpoints",
    "loras",
    "vae",
    "diffusion_models",
    "unet",
    "text_encoders",
    "clip",
    "controlnet",
    "upscale_models",
)
NODES = {
    "checkpoints": "objets_checkpoints",
    "loras": "objets_loras",
    "vae": "objets_vae",
    "diffusion_models": "objets_unet",
    "text_encoders": "objets_clip",
}
# Old folder names: the same models.
ALIAS = {"unet": "diffusion_models", "clip": "text_encoders"}
# The file name tells which model family (hence which nodes) is needed.
FAMILIES = (
    ("image_zimage", ("z_image", "zimage", "z-image")),
    ("image_qwen", ("qwen",)),
    ("image_flux", ("flux",)),
)
RE_MARKER = re.compile(r"\{([a-z_][a-z_0-9]*)\}")
RE_WHOLE_MARKER = re.compile(r"^\{([a-z_][a-z_0-9]*)\}$")
TYPES = ("image", "video", "son")
DEFAULT_TIMEOUT = {"image": 600, "video": 3600, "son": 900}
# And their subdomains (the files are served by content delivery networks of these sites).
HOSTS_DOWNLOAD = (
    "huggingface.co",
    "hf.co",
    "civitai.com",
)
KINDS_DOWNLOAD = ("checkpoints", "loras", "vae", "diffusion_models", "text_encoders", "controlnet", "upscale_models")
MAX_SIZE_MODEL = 60 * 1024**3
DOWNLOAD = {"etat": "", "nom": "", "fait": 0, "total": 0, "erreur": "", "arret": threading.Event()}
LOCK_DOWNLOAD = threading.Lock()

CACHE = {"modeles": (0, None)}
# The last installation folder found: looking for it in the processes is costly (PowerShell), so only on demand.
DETECTION = {"dossier": ""}

# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, CACHE, DETECTION, DOWNLOAD, initial=True)
