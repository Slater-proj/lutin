"""Starting a program: bounded output (head and tail kept), stop and time limit, and stopping a process with all
its children."""

import ctypes
import os
import subprocess
import threading
import time

from .windows_job import limit_process_memory


def kill_tree(pid):
    """Arrête un processus et tous ses sous-processus (cmd laisse sinon les tests tourner en arrière-plan)."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True)
    else:
        try:
            os.killpg(
                os.getpgid(pid), 9
            )  # la commande a son propre groupe (voir lancer_processus) : ses sous-processus s'arrêtent avec elle
        except OSError:
            try:
                os.kill(pid, 9)
            except OSError:
                pass


BOUNDED_OUTPUT = 200_000  # octets gardés au début ET à la fin de ce qu'une commande écrit : le reste est jeté (une commande qui affiche des gigaoctets ne remplit pas la RAM)


class Buffer:
    """Garde le début et la fin d'un flux (jamais plus de 2 × borne en mémoire) ; le milieu est compté puis jeté."""

    def __init__(self, borne):
        self.borne, self.tete, self.queue, self.omis = borne, bytearray(), bytearray(), 0

    def ajouter(self, morceau):
        if len(self.tete) < self.borne:
            pris = morceau[: self.borne - len(self.tete)]
            self.tete += pris
            morceau = morceau[len(pris) :]
        if morceau:
            self.queue += morceau
            if len(self.queue) > self.borne:
                exces = len(self.queue) - self.borne
                self.omis += exces
                del self.queue[:exces]

    def octets(self):
        milieu = (f"\n... ({self.omis} octets omis) ...\n").encode() if self.omis else b""
        return bytes(self.tete) + milieu + bytes(self.queue)


def read_stream(flux, tampon):
    try:
        while True:
            morceau = flux.read1(65536)
            if not morceau:
                break
            tampon.ajouter(morceau)
    except (OSError, ValueError):
        pass


def start_process(cmd, shell, cwd, stop=None, delai=240, limite_ram=0):
    """Lance une commande ; renvoie (code, sortie, raison) avec raison = None, « delai » ou « stop » (arrêt demandé par l'utilisateur).
    La sortie est bornée (début + fin) et la mémoire de la commande peut être limitée (limite_ram, en octets, Windows)."""
    p = subprocess.Popen(
        cmd,
        shell=shell,
        cwd=cwd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        **({} if os.name == "nt" else {"start_new_session": True}),
    )
    job = limit_process_memory(p, limite_ram)
    sortie, erreur = Buffer(BOUNDED_OUTPUT), Buffer(BOUNDED_OUTPUT)
    lecteurs = [
        threading.Thread(target=read_stream, args=(p.stdout, sortie), daemon=True),
        threading.Thread(target=read_stream, args=(p.stderr, erreur), daemon=True),
    ]
    for t in lecteurs:
        t.start()
    fin, raison = time.time() + delai, None
    try:
        while p.poll() is None:
            if stop is not None and stop.is_set():
                raison = "stop"
                break
            if time.time() > fin:
                raison = "delai"
                break
            time.sleep(0.2)
        if raison:
            kill_tree(p.pid)
            try:
                p.wait(5)
            except subprocess.TimeoutExpired:
                pass
        for t, flux in zip(lecteurs, (p.stdout, p.stderr)):
            t.join(
                1.5
            )  # un sous-processus resté en arrière-plan peut garder le tube ouvert : on n'attend pas indéfiniment
            if not t.is_alive():
                flux.close()  # lu jusqu'au bout : le tube est rendu tout de suite, sans attendre le ramasse-miettes (un tube encore lu reste à son lecteur)
    finally:
        if job and os.name == "nt":
            ctypes.windll.kernel32.CloseHandle(job)
    return (p.returncode if raison is None else None), sortie.octets() + erreur.octets(), raison
