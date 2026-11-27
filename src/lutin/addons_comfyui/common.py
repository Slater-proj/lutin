"""Constants and shared state of the ComfyUI add-on: identifier, folder and model tables, download and detection state."""

import re
import threading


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
ALIAS = {"unet": "diffusion_models", "clip": "text_encoders"}  # anciens noms de dossiers : mêmes modèles
FAMILIES = (
    ("image_zimage", ("z_image", "zimage", "z-image")),
    ("image_qwen", ("qwen",)),
    ("image_flux", ("flux",)),
)  # le nom du fichier dit quelle famille de modèle (donc quels nœuds) il faut
RE_MARKER = re.compile(r"\{([a-z_][a-z_0-9]*)\}")
RE_WHOLE_MARKER = re.compile(r"^\{([a-z_][a-z_0-9]*)\}$")
TYPES = ("image", "video", "son")
DEFAULT_TIMEOUT = {"image": 600, "video": 3600, "son": 900}
HOSTS_DOWNLOAD = (
    "huggingface.co",
    "hf.co",
    "civitai.com",
)  # et leurs sous-domaines (les fichiers sont servis par des réseaux de diffusion de ces sites)
KINDS_DOWNLOAD = ("checkpoints", "loras", "vae", "diffusion_models", "text_encoders", "controlnet", "upscale_models")
MAX_SIZE_MODEL = 60 * 1024**3
DOWNLOAD = {"etat": "", "nom": "", "fait": 0, "total": 0, "erreur": "", "arret": threading.Event()}
LOCK_DOWNLOAD = threading.Lock()

CACHE = {"modeles": (0, None)}
DETECTION = {
    "dossier": ""
}  # le dernier dossier d'installation trouvé : le chercher dans les processus coûte (PowerShell), donc seulement à la demande
