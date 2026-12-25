# Installe ou met a jour Lutin pour l'utilisateur courant (sans droits administrateur) :
#   irm https://raw.githubusercontent.com/Slater-proj/lutin/main/installateur/install.ps1 | iex
# Ce que fait ce script, et rien d'autre :
#   1. cherche Python 3.12 ou plus ; sinon l'installe pour l'utilisateur avec winget (Python.Python.3.12)
#   2. cree (ou reutilise) un environnement prive dans %LOCALAPPDATA%\Programs\Lutin et y installe Lutin
#      - fait par un Python trop ancien : il est refait ; tes donnees, ailleurs, ne sont pas touchees
#      - deja installe a la meme version : il ne change rien et le dit ; version differente : mise a jour
#   3. ajoute la commande " lutin " au PATH de l'utilisateur (une seule fois)
#   4. lance " lutin setup " (sans effet si Lutin est deja configure) sauf avec -SansSetup
# Parametres : -Source (ou variable LUTIN_SOURCE) = ce qu'il faut passer a pip (une roue, une adresse) ; par defaut : la derniere publication GitHub de Slater-proj/lutin.
#              -Dossier = ou installer (defaut : %LOCALAPPDATA%\Programs\Lutin) ; -SansPath = ne pas toucher au PATH ; -SansSetup.
param([switch]$SansSetup, [switch]$SansPath, [string]$Source = $env:LUTIN_SOURCE, [string]$Dossier = "")

$ErrorActionPreference = "Stop"
function Info($m)  { Write-Host "[Lutin] $m" -ForegroundColor Cyan }
$langue = if ($env:LUTIN_LANGUE) { $env:LUTIN_LANGUE.ToLower() } else { (Get-Culture).TwoLetterISOLanguageName }        # francais si le systeme est en francais, anglais sinon
function T($fr, $en) { if ($langue -like "fr*") { $fr } else { $en } }
function Echec($m) { if (Get-Command Remettre-Ancien -ErrorAction SilentlyContinue) { Remettre-Ancien }; Write-Host "[$(T 'ERREUR' 'ERROR')] $m" -ForegroundColor Red; exit 1 }

# Sans -Source : la derniere publication de https://github.com/Slater-proj/lutin (jamais le nom nu " lutin " sur PyPI : c'est un autre projet).
$marqueur = ""
if (-not $Source) { $marqueur = "github:Slater-proj/lutin" }
$dossier = if ($Dossier) { $Dossier } else { Join-Path $env:LOCALAPPDATA "Programs\Lutin" }
$venv    = Join-Path $dossier "venv"
$bin     = Join-Path $dossier "bin"
$pyvenv  = Join-Path $venv "Scripts\python.exe"

function Trouver-Python {
    foreach ($cmd in @(@("py", "-3"), @("python"), @("python3"))) {
        $exe = Get-Command $cmd[0] -ErrorAction SilentlyContinue
        if (-not $exe -or $exe.Source -like "*\WindowsApps\*") { continue }       # le faux python du Microsoft Store n'est pas un vrai Python
        $args = @($cmd | Select-Object -Skip 1) + @("-c", "import sys; print(int(sys.version_info >= (3, 12)))")
        try { if ((& $exe.Source @args 2>$null) -eq "1") { return @($exe.Source) + @($cmd | Select-Object -Skip 1) } } catch { }
    }
    return
}

function Version-Installee {
    if (-not (Test-Path $pyvenv)) { return "" }
    try { $v = (& $pyvenv -m lutin --version 2>$null); if ($LASTEXITCODE -eq 0 -and $v) { return ($v -replace "^Lutin\s*", "").Trim() } } catch { }
    return ""
}

function Convient-Venv {
    if (-not (Test-Path $pyvenv)) { return $false }
    try { return ((& $pyvenv -c "import sys; print(int(sys.version_info >= (3, 12)))" 2>$null) -eq "1") } catch { return $false }
}

# L'ancien environnement attend a cote jusqu'a ce que le nouveau reponde : un echec le remet en place.
$ancien = Join-Path $dossier "venv.ancien"
$script:aRemettre = $false
function Remettre-Ancien {
    if (-not $script:aRemettre) { return }
    $script:aRemettre = $false
    Remove-Item -Recurse -Force $venv -ErrorAction SilentlyContinue
    Move-Item $ancien $venv
}

$avant = Version-Installee
if (-not (Convient-Venv)) {
    $python = @(Trouver-Python)          # @() : sans cela un seul element (python seul, sans py -3) deviendrait une chaine et $python[0] serait sa premiere lettre
    if (-not $python) {
        if (-not (Get-Command winget -ErrorAction SilentlyContinue)) { Echec (T "Python 3.12 ou plus est requis. Installe-le depuis https://www.python.org/downloads/ puis relance ce script." "Python 3.12 or more is required. Install it from https://www.python.org/downloads/ then run this script again.") }
        Info (T "Python n'est pas installe : installation pour l'utilisateur courant (winget)..." "Python is not installed: installing it for the current user (winget)...")
        winget install --id Python.Python.3.12 --scope user --silent --accept-package-agreements --accept-source-agreements | Out-Null
        $env:Path = [Environment]::GetEnvironmentVariable("Path", "User") + ";" + [Environment]::GetEnvironmentVariable("Path", "Machine")
        $python = @(Trouver-Python)          # @() : sans cela un seul element (python seul, sans py -3) deviendrait une chaine et $python[0] serait sa premiere lettre
        if (-not $python) {
            $essai = Get-ChildItem "$env:LOCALAPPDATA\Programs\Python\Python3*\python.exe" -ErrorAction SilentlyContinue | Sort-Object FullName -Descending | Select-Object -First 1
            if ($essai) { $python = @($essai.FullName) } else { Echec (T "Python est installe mais introuvable : ferme cette fenetre, ouvre-en une nouvelle et relance le script." "Python is installed but cannot be found: close this window, open a new one and run the script again.") }
        }
    }
    Info "Python : $($python -join ' ')"
    New-Item -ItemType Directory -Force -Path $dossier | Out-Null
    if (Test-Path $venv) {
        Info (T "L'environnement prive vient d'un Python trop ancien : il est refait, tes donnees restent." "The private environment comes from a Python that is too old: it is made again, your data stays.")
        if (Test-Path $ancien) { Remove-Item -Recurse -Force $ancien }
        try { Move-Item $venv $ancien } catch { Echec (T "L'environnement de Lutin est utilise : arrete Lutin, puis relance ce script." "Lutin's environment is in use: stop Lutin, then run this script again.") }
        $script:aRemettre = $true
    }
    Info (T "Creation de l'environnement prive..." "Creating the private environment...")
    & $python[0] @($python | Select-Object -Skip 1) -m venv $venv
    if ($LASTEXITCODE -ne 0) { Echec (T "Impossible de creer l'environnement Python." "Could not create the Python environment.") }
}
New-Item -ItemType Directory -Force -Path $bin | Out-Null

function Resoudre-Derniere-Release($depot) {
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12          # GitHub refuse les anciens protocoles (Windows PowerShell 5.1)
    try { $r = Invoke-RestMethod "https://api.github.com/repos/$depot/releases/latest" -Headers @{ "User-Agent" = "lutin-installation" } -TimeoutSec 30 }
    catch { Echec (T "Impossible de lire la derniere version de Lutin sur GitHub ($depot) : $($_.Exception.Message). Pas d'internet, ou pas encore de publication : passe -Source <fichier.whl ou adresse> pour installer autrement." "Could not read the latest Lutin version on GitHub ($depot): $($_.Exception.Message). No internet, or no release yet: pass -Source <file.whl or address> to install another way.") }
    $roue = $r.assets | Where-Object { $_.name -like "*.whl" } | Select-Object -First 1
    if (-not $roue) { Echec (T "La derniere publication de $depot n'a pas de fichier .whl." "The latest release of $depot has no .whl file.") }
    return $roue.browser_download_url
}
if ($marqueur) { $Source = Resoudre-Derniere-Release "Slater-proj/lutin" }

Info (T "Verification de Lutin ($Source)..." "Checking Lutin ($Source)...")
& $pyvenv -m pip install --upgrade --quiet pip
# La roue d'abord, dans un dossier a part : elle contient la liste exacte de ses dependances, avec leurs empreintes (ADR 0053).
# Elles sont installees avant Lutin : si l'une manque ou ne correspond pas, la version en place n'est pas touchee.
$travail = Join-Path ([IO.Path]::GetTempPath()) ("lutin-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Force -Path $travail | Out-Null
try {
    & $pyvenv -m pip wheel --no-deps --quiet -w $travail $Source
    $roue = Get-ChildItem $travail -Filter "*.whl" | Select-Object -First 1
    if ($LASTEXITCODE -ne 0 -or -not $roue) { Echec (T "pip n'a pas pu lire Lutin ($Source)." "pip could not read Lutin ($Source).") }
    & $pyvenv -m zipfile -e $roue.FullName (Join-Path $travail "roue")
    $verrou = Join-Path $travail "roue\lutin\data\requirements.txt"
    if (Test-Path $verrou) {
        & $pyvenv -m pip install --quiet --require-hashes --only-binary :all: -r $verrou
        if ($LASTEXITCODE -ne 0) { Echec (T "pip n'a pas pu installer les dependances de Lutin (rien n'a change)." "pip could not install the dependencies of Lutin (nothing changed).") }
    }
    & $pyvenv -m pip install --upgrade --quiet $roue.FullName
    $code = $LASTEXITCODE
} finally { Remove-Item -Recurse -Force $travail -ErrorAction SilentlyContinue }
if ($code -ne 0) { Echec (T "pip n'a pas pu installer Lutin ($Source)." "pip could not install Lutin ($Source).") }
$apres = Version-Installee
if (-not $apres) { Echec (T "Lutin est installe mais ne repond pas (python -m lutin --version)." "Lutin is installed but does not answer (python -m lutin --version).") }
$script:aRemettre = $false
if (Test-Path $ancien) { Remove-Item -Recurse -Force $ancien -ErrorAction SilentlyContinue }
Set-Content -Path (Join-Path $dossier "source.txt") -Value $(if ($marqueur) { $marqueur } else { $Source }) -Encoding ASCII          # pour " lutin update "
if (-not $avant) { Info (T "Lutin $apres installe." "Lutin $apres installed.") }
elseif ($avant -eq $apres) { Info (T "Lutin $apres : deja a jour, rien a faire." "Lutin $apres : already up to date, nothing to do.") }
else { Info (T "Lutin mis a jour : $avant -> $apres." "Lutin updated: $avant -> $apres.") }

# La commande " lutin " : un petit lanceur dans un dossier ajoute au PATH de l'utilisateur.
$lanceur = Join-Path $bin "lutin.cmd"
$contenu = "@echo off`r`n`"$pyvenv`" -m lutin %*`r`n"
if (-not (Test-Path $lanceur) -or ((Get-Content -Raw $lanceur) -ne $contenu)) { Set-Content -Path $lanceur -Value $contenu -Encoding ASCII -NoNewline }
if (-not $SansPath) {
    $chemin = [Environment]::GetEnvironmentVariable("Path", "User")
    if (($chemin -split ";") -notcontains $bin) {
        [Environment]::SetEnvironmentVariable("Path", ($chemin.TrimEnd(";") + ";" + $bin), "User")
        Info (T "Dossier ajoute au PATH : $bin (ouvre une nouvelle fenetre pour utiliser lutin partout)." "Folder added to the PATH: $bin (open a new window to use lutin everywhere).")
    }
}
$env:Path += ";$bin"

if (-not $SansSetup) { & $lanceur setup }
else { Write-Host (T "Pour continuer :  lutin setup" "To continue:  lutin setup") }
