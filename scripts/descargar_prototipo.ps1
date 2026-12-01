#requires -Version 5.1
[CmdletBinding()]
param(
    [string]$CarpetaDescargas,
    [string]$Distribucion = 'Ubuntu-24.04',
    [uri]$PaginaDescarga,
    [string]$PythonLinux = 'python3.12',
    [ValidateRange(0, 1440)][int]$EsperaMinutos = 30,
    [switch]$Conectado,
    [switch]$SoloPreparar,
    [switch]$NoAbrirPagina
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
if ($PaginaDescarga -and (-not $PaginaDescarga.IsAbsoluteUri -or
        $PaginaDescarga.Scheme -ne 'https' -or $PaginaDescarga.UserInfo)) {
    throw 'PaginaDescarga debe ser una URL HTTPS absoluta sin credenciales.'
}
$nombreArchivo = 'vigilancia-mercurio-bolivia-offline-0.2.0-linux-x86_64.tar.gz'
$huellaArchivo = 'c00daa2f12d9ae62aefeba86a76d1350d9e4e937ce27e67c40033dac56f2fd56'
$tamanoArchivo = 321610117

if (-not $CarpetaDescargas) {
    $clave = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders'
    $idDescargas = '{374DE290-123F-4565-9164-39C4925E467B}'
    $perfil = Get-ItemProperty -LiteralPath $clave -Name $idDescargas -ErrorAction SilentlyContinue
    if ($null -ne $perfil) {
        $CarpetaDescargas = [Environment]::ExpandEnvironmentVariables($perfil.$idDescargas)
    } else {
        $CarpetaDescargas = Join-Path $HOME 'Downloads'
    }
}
$descargas = (Resolve-Path -LiteralPath $CarpetaDescargas).ProviderPath
$carpeta = Join-Path $descargas 'Vigilancia-Mercurio-Bolivia-0.2.0'
[void](New-Item -ItemType Directory -Path $carpeta -Force)
$archivo = Join-Path $carpeta $nombreArchivo
$script:PaginaIndicada = $false
$modo = 'offline'
Write-Host "Archivos de instalacion en $carpeta"

function Test-Archivo {
    param([string]$Ruta, [long]$Bytes, [string]$Sha256)
    $item = Get-Item -LiteralPath $Ruta -ErrorAction SilentlyContinue
    if ($null -eq $item -or $item.PSIsContainer -or $item.Length -ne $Bytes) { return $false }
    return (Get-FileHash -LiteralPath $Ruta -Algorithm SHA256).Hash -ieq $Sha256
}

# Descarta descargas parciales y admite los sufijos de Pages y del navegador.
function Importar-Archivo {
    param([string]$Nombre, [long]$Bytes, [string]$Sha256)
    $destino = Join-Path $carpeta $Nombre
    if (Test-Archivo $destino $Bytes $Sha256) { return $true }
    $base = [regex]::Escape([IO.Path]::GetFileNameWithoutExtension($Nombre))
    $extension = [regex]::Escape([IO.Path]::GetExtension($Nombre))
    $patron = '^' + $base + '(?:[- _(].*)?' + $extension + '$'
    foreach ($origen in @($descargas, $carpeta)) {
        $candidatos = Get-ChildItem -LiteralPath $origen -File |
            Where-Object { $_.Name -match $patron -and $_.Length -eq $Bytes -and $_.FullName -ne $destino } |
            Sort-Object LastWriteTime -Descending
        foreach ($candidato in $candidatos) {
            $temporal = Join-Path $carpeta ([guid]::NewGuid().ToString() + '.tmp')
            try {
                for ($intento = 1; $intento -le 3; $intento++) {
                    try {
                        Copy-Item -LiteralPath $candidato.FullName -Destination $temporal -Force
                        if (Test-Archivo $temporal $Bytes $Sha256) {
                            Move-Item -LiteralPath $temporal -Destination $destino -Force
                            return $true
                        }
                        break
                    } catch [System.IO.IOException] {
                        if ($intento -lt 3) { Start-Sleep -Milliseconds (250 * $intento) }
                    }
                }
            } finally {
                if (Test-Path -LiteralPath $temporal) { Remove-Item -LiteralPath $temporal -Force }
            }
        }
    }
    return $false
}

function Esperar-Archivos {
    param([object[]]$Archivos, [int]$YaVerificados, [int]$Total = 33)
    $pendientes = @($Archivos)
    $limite = [DateTime]::UtcNow.AddMinutes($EsperaMinutos)
    do {
        $faltantes = foreach ($entrada in $pendientes) {
            if (Importar-Archivo $entrada.Nombre $entrada.Bytes $entrada.Sha256) {
                $YaVerificados++
                Write-Host ("OK {0} de {1}  {2}" -f $YaVerificados, $Total, $entrada.Nombre)
                Write-Progress -Activity 'Archivos de la entrega verificados' -Status "$YaVerificados de $Total" -PercentComplete (100 * $YaVerificados / $Total)
            } else {
                $entrada
            }
        }
        $pendientes = @($faltantes | Where-Object { $null -ne $_ })
        if ($pendientes.Count -eq 0) { return }
        if (-not $script:PaginaIndicada -and $EsperaMinutos -gt 0) {
            Write-Host "Descargue en el navegador los archivos de la modalidad seleccionada directamente en $descargas"
            if ($PaginaDescarga -and -not $NoAbrirPagina) {
                Start-Process $PaginaDescarga.AbsoluteUri
            }
            $script:PaginaIndicada = $true
        }
        if ([DateTime]::UtcNow -ge $limite) {
            $nombres = ($pendientes | ForEach-Object { $_.Nombre }) -join ', '
            throw "Faltan archivos validos: $nombres. Use Reintentar en la lista de descargas del navegador y ejecute de nuevo el script."
        }
        Start-Sleep -Seconds 3
    } while ($true)
}

function Unir-Archivos {
    param([object[]]$Partes, [string]$Archivo, [long]$Bytes, [string]$Sha256)
    $temporal = Join-Path $carpeta ([guid]::NewGuid().ToString() + '.tar.gz.tmp')
    try {
        $salida = [IO.File]::Open($temporal, [IO.FileMode]::CreateNew)
        try {
            for ($i = 0; $i -lt $Partes.Count; $i++) {
                Write-Progress -Activity 'Ensamblando el TAR.GZ' -Status $Partes[$i].Nombre -PercentComplete (100 * $i / $Partes.Count)
                $entrada = [IO.File]::OpenRead((Join-Path $carpeta $Partes[$i].Nombre))
                try { $entrada.CopyTo($salida) } finally { $entrada.Dispose() }
            }
        } finally {
            $salida.Dispose()
            Write-Progress -Activity 'Ensamblando el TAR.GZ' -Completed
        }
        if (-not (Test-Archivo $temporal $Bytes $Sha256)) {
            throw 'Fallo la verificacion de tamano o SHA-256 del TAR.GZ ensamblado.'
        }
        Move-Item -LiteralPath $temporal -Destination $Archivo -Force
    } finally {
        if (Test-Path -LiteralPath $temporal) { Remove-Item -LiteralPath $temporal -Force }
    }
}

if (Importar-Archivo $nombreArchivo $tamanoArchivo $huellaArchivo) {
    Write-Host 'TAR.GZ completo existente verificado por tamano y SHA-256.'
} elseif ($Conectado) {
    $modo = 'conectado'
    $nombreArchivo = 'mercurio-noble-conectado.tar.gz'
    $archivo = Join-Path $carpeta $nombreArchivo
    $tamanoArchivo = 41135242
    $huellaArchivo = 'b635bf858933ba069db30057d5f753631220e48dafc17b6d7d621fbd5aa731de'
    if (-not (Importar-Archivo $nombreArchivo $tamanoArchivo $huellaArchivo)) {
        $partes = @(
            @{ Nombre = 'mercurio-noble-conectado-part-00.bin'; Bytes = 10485760; Sha256 = '7cca0e144f8be1fe0140f971ef257bfaa09438fff14de206ce4086d706f5e2c4' }
            @{ Nombre = 'mercurio-noble-conectado-part-01.bin'; Bytes = 10485760; Sha256 = 'b7644eb45679474cae2a5b7b7eecf19694470bd8a9b6a29e7ac7239808b22a10' }
            @{ Nombre = 'mercurio-noble-conectado-part-02.bin'; Bytes = 10485760; Sha256 = '7cbf3271ed1b5cf193091ac4e775cf6f199805b82821d0eb9b500d4136f7bba8' }
            @{ Nombre = 'mercurio-noble-conectado-part-03.bin'; Bytes = 9677962; Sha256 = 'd15447975594186af8376e52f02f0d02fdc3ab06ee51652d1be7200a6452cf7d' }
        )
        Esperar-Archivos $partes 0 4
        Write-Progress -Activity 'Archivos de la entrega verificados' -Completed
        Unir-Archivos $partes $archivo $tamanoArchivo $huellaArchivo
    }
} else {
    $sumaExterna = "$nombreArchivo.sha256"
    $sumasPartes = 'mercurio-0.2.0-partes.sha256'
    $control = @(
        @{ Nombre = $sumaExterna; Bytes = 128; Sha256 = 'c289570dfb9813bfdb13a574e44611c2309378955c54c9ec2ce281f6c5913214' }
        @{ Nombre = $sumasPartes; Bytes = 2883; Sha256 = 'a5c603bff331bedb35c12d8493205fcfc49cb79498cd57bd8676feb87a6cee45' }
    )
    Esperar-Archivos $control 0

    $lineaExterna = (Get-Content -LiteralPath (Join-Path $carpeta $sumaExterna) -Raw).TrimEnd()
    if ($lineaExterna -cne "$huellaArchivo  $nombreArchivo") {
        throw 'El checksum externo difiere del SHA-256 oficial.'
    }
    $lineas = @(Get-Content -LiteralPath (Join-Path $carpeta $sumasPartes))
    if ($lineas.Count -ne 31) { throw 'Se esperaban 31 huellas individuales.' }
    $partes = for ($i = 0; $i -lt 31; $i++) {
        $nombre = 'mercurio-0.2.0-part-{0:00}.bin' -f $i
        if ($lineas[$i] -cnotmatch ('^([0-9a-f]{64})  ' + [regex]::Escape($nombre) + '$')) {
            throw "Entrada de checksum no valida para $nombre"
        }
        $bytes = if ($i -eq 30) { 7037317 } else { 10485760 }
        @{ Nombre = $nombre; Bytes = $bytes; Sha256 = $Matches[1] }
    }
    Esperar-Archivos $partes 2
    Write-Progress -Activity 'Archivos de la entrega verificados' -Completed
    Unir-Archivos $partes $archivo $tamanoArchivo $huellaArchivo
}
Write-Host "TAR.GZ verificado: $tamanoArchivo bytes, SHA-256 $huellaArchivo"
if ($SoloPreparar) { return }

$wsl = Join-Path $env:SystemRoot 'System32\wsl.exe'
if (-not [Environment]::Is64BitProcess -or -not (Test-Path -LiteralPath $wsl -PathType Leaf)) {
    throw 'Abra PowerShell de 64 bits en Windows y compruebe que WSL esta instalado.'
}
$prefijo = @('--distribution', $Distribucion, '--exec')
$rutaLinux = & $wsl @prefijo wslpath -a -u $archivo
if ($LASTEXITCODE -ne 0 -or -not $rutaLinux) {
    throw "No se pudo acceder a la distribucion '$Distribucion'. Consulte wsl.exe --list --quiet."
}
$rutaLinux = ([string]$rutaLinux).Trim()
$homeLinux = & $wsl @prefijo printenv HOME
if ($LASTEXITCODE -ne 0 -or -not $homeLinux) { throw 'No se pudo obtener HOME desde WSL.' }
$homeLinux = ([string]$homeLinux).Trim()

$instalar = @'
set -euo pipefail
umask 077
origen=$1
sha=$2
python=$3
bytes=$4
modo=$5
base="$HOME/.local/share/vigilancia-mercurio-bolivia/0.2.0-noble"
nombre=${origen##*/}
huella_inventario=f8b3272b804d148bf5905d03be0071d9d2d86c512156377cded6a37e3718f644
archivo="$base/$nombre"
raiz="$base/vigilancia-mercurio-bolivia-offline"
marca="$base/entorno-verificado"
bd=data/local/vigilancia.db

mkdir -p -- "$base"
exec 9>"$base/instalacion.lock"
flock 9

verificar() {
    test -f "$1" &&
    test "$(stat -c %s -- "$1")" -eq "$bytes" &&
    printf '%s  %s\n' "$sha" "$1" | sha256sum --check --status -
}

copia=
extraccion=
marca_tmp=
actualizacion=
limpiar() {
    if [[ -n $copia ]]; then rm -f -- "$copia"; fi
    if [[ -n $extraccion ]]; then rm -rf -- "$extraccion"; fi
    if [[ -n $marca_tmp ]]; then rm -f -- "$marca_tmp"; fi
    if [[ -n $actualizacion ]]; then rm -f -- "$actualizacion"; fi
}
trap limpiar EXIT

if ! verificar "$archivo"; then
    copia=$(mktemp "$base/.copia.XXXXXXXX")
    for intento in 1 2 3; do
        printf 'Copiando el paquete a WSL (intento %s de 3)...\n' "$intento"
        if cp -- "$origen" "$copia" && verificar "$copia"; then
            mv -f -- "$copia" "$archivo"
            copia=
            break
        fi
        sleep "$intento"
    done
fi
verificar "$archivo" || { echo 'Fallo la verificacion del TAR.GZ dentro de WSL.' >&2; exit 1; }

revisar_plataforma() {
    if ! command -v -- "$python" >/dev/null ||
       ! (cd "$1" && "$python" -I -c 'import runpy; runpy.run_path("scripts/check_environment.py")["check_platform"]()'); then
        echo 'Se requiere Linux x86_64, CPython 3.12.3+ dentro de 3.12, glibc 2.39+ y SQLite 3.37+.' >&2
        exit 24
    fi
    if ! "$python" -I -c 'import ctypes, ensurepip, venv; ctypes.CDLL("libgomp.so.1")'; then
        echo 'Falta python3.12-venv/ensurepip o libgomp1. Consulte la guia de Ubuntu para instalarlos.' >&2
        exit 25
    fi
}

verificar_inventario() (
    cd "$1"
    printf '%s  SHA256SUMS\n' "$huella_inventario" | sha256sum --check --status -
    sha256sum --check --strict --quiet SHA256SUMS
)

if [[ ! -e $raiz ]]; then
    extraccion=$(mktemp -d "$base/.extraccion.XXXXXXXX")
    tar -xzf "$archivo" -C "$extraccion"
    paquete="$extraccion/vigilancia-mercurio-bolivia-offline"
    if [[ $modo == offline ]]; then
        (cd "$paquete" && sha256sum --check --strict --quiet SHA256SUMS)
        actualizacion=$(mktemp "$base/.compatibilidad.XXXXXXXX")
        base64 -d > "$actualizacion" <<'COMPATIBILIDAD'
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
COMPATIBILIDAD
        printf '%s  %s\n' '510129f8e09ce7e09adff906ace4efd38f4b155047c89290aa0394f206d24b83' "$actualizacion" | sha256sum --check --status -
        tar -xzf "$actualizacion" -C "$paquete"
    else
        revisar_plataforma "$paquete"
        "$python" -I "$extraccion/fetch_wheels.py" "$paquete/wheelhouse"
    fi
    verificar_inventario "$paquete"
    mv -T -- "$paquete" "$raiz"
fi
verificar_inventario "$raiz"
echo 'SHA256SUMS interno: OK'
revisar_plataforma "$raiz"
cd "$raiz"

entorno=
if [[ -f $marca ]]; then read -r entorno < "$marca"; fi
if [[ $entorno =~ ^\.venv(-[[:alnum:]-]+)?$ && -x $entorno/bin/python ]]; then
    if "$entorno/bin/python" -I -m pip --isolated --disable-pip-version-check check; then
        echo "Entorno offline verificado existente: $entorno"
        exit 0
    fi
fi

entorno=.venv
if [[ -e $entorno || -L $entorno ]]; then
    entorno=".venv-$(date -u +%Y%m%dT%H%M%S)-$$"
fi
"$python" scripts/setup_offline.py --venv "$entorno" --database "$bd"
marca_tmp=$(mktemp "$base/.entorno.XXXXXXXX")
printf '%s\n' "$entorno" > "$marca_tmp"
mv -f -- "$marca_tmp" "$marca"
marca_tmp=
'@

# La ultima linea es un comentario, incluso si PowerShell agrega CRLF en la tuberia.
$entradaWsl = ($instalar -replace "`r`n", "`n") + "`n# Fin"
$codificacionAnterior = $OutputEncoding
try {
    $OutputEncoding = [Text.UTF8Encoding]::new($false)
    $entradaWsl | & $wsl @prefijo bash -s -- $rutaLinux $huellaArchivo $PythonLinux $tamanoArchivo $modo
    $estadoInstalacion = $LASTEXITCODE
} finally {
    $OutputEncoding = $codificacionAnterior
}
if ($estadoInstalacion -ne 0) {
    throw "Instalacion offline detenida en WSL (codigo $estadoInstalacion). Revise el mensaje anterior."
}

$baseLinux = "$homeLinux/.local/share/vigilancia-mercurio-bolivia/0.2.0-noble"
$entornoLinux = & $wsl @prefijo cat "$baseLinux/entorno-verificado"
if ($LASTEXITCODE -ne 0 -or ([string]$entornoLinux).Trim() -cnotmatch '^\.venv(-[A-Za-z0-9-]+)?$') {
    throw 'No se encontro un entorno offline verificado.'
}
$entornoLinux = ([string]$entornoLinux).Trim()
Write-Host 'Iniciando Streamlit en http://localhost:8501. Ctrl+C para cerrar.'
& $wsl @prefijo $PythonLinux "$baseLinux/vigilancia-mercurio-bolivia-offline/scripts/start_offline.py" --venv $entornoLinux --database 'data/local/vigilancia.db' --port 8501
if ($LASTEXITCODE -ne 0) { throw "Streamlit termino con codigo $LASTEXITCODE." }
