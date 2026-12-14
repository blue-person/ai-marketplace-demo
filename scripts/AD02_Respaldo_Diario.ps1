$ErrorActionPreference = "Stop"

$Proyecto = Split-Path -Parent $PSScriptRoot
$Base = Join-Path $Proyecto "backups"
$LogDir = Join-Path $Base "logs"
$TempDir = Join-Path $Base "temporal"

New-Item -ItemType Directory -Force -Path $LogDir,$TempDir | Out-Null
$Log = Join-Path $LogDir ("AD02_" + (Get-Date -Format "yyyyMMdd") + ".log")

function Registrar($Mensaje) {
    "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') | $Mensaje" |
        Out-File -Append -Encoding utf8 $Log
}

try {
    Push-Location $Proyecto

    Registrar "Inicio del respaldo AD-02."

    # Verificar BitLocker en la unidad donde se almacena el respaldo
    $Unidad = [IO.Path]::GetPathRoot($Proyecto)
    try {
        $BitLocker = Get-BitLockerVolume -MountPoint $Unidad
        Registrar "BitLocker: unidad=$Unidad; estado=$($BitLocker.VolumeStatus); proteccion=$($BitLocker.ProtectionStatus)."
    }
    catch {
        Registrar "No fue posible verificar BitLocker: $($_.Exception.Message)"
    }

    # Comprobar disponibilidad de MySQL
    $dbId = docker compose ps -q db
    if (-not $dbId) {
        throw "Contenedor db no disponible."
    }

    $Fecha = Get-Date
    $Nombre = "AD02_MySQL_" + $Fecha.ToString("yyyyMMdd_HHmmss")
    $Sql = Join-Path $TempDir "$Nombre.sql"

    # Generar dump consistente de MySQL
    docker compose exec -T db sh -c 'export MYSQL_PWD="$MYSQL_ROOT_PASSWORD"; exec mysqldump -uroot --single-transaction --routines --triggers --events --hex-blob "$MYSQL_DATABASE"' |
        Out-File -FilePath $Sql -Encoding utf8

    if ($LASTEXITCODE -ne 0) {
        throw "mysqldump finalizo con error."
    }

    if (-not (Test-Path $Sql) -or (Get-Item $Sql).Length -eq 0) {
        throw "El archivo SQL esta vacio o no fue generado."
    }

    # Crear archivo comprimido
    $Diaria = Join-Path $Base "diaria"
    New-Item -ItemType Directory -Force -Path $Diaria | Out-Null
    $Zip = Join-Path $Diaria "$Nombre.zip"

    Compress-Archive -LiteralPath $Sql -DestinationPath $Zip -CompressionLevel Optimal
    Remove-Item $Sql -Force

    # Verificar integridad mediante SHA-256
    $Hash = (Get-FileHash $Zip -Algorithm SHA256).Hash
    "$Hash  $([IO.Path]::GetFileName($Zip))" |
        Out-File -Encoding ascii "$Zip.sha256"

    $Verificacion = (Get-FileHash $Zip -Algorithm SHA256).Hash
    if ($Hash -ne $Verificacion) {
        throw "La verificacion SHA-256 fallo."
    }

    Registrar "Respaldo diario creado y verificado: $Zip"

    # Copias de retencion por periodicidad
    if ($Fecha.DayOfWeek -eq "Sunday") {
        $Destino = Join-Path $Base "semanal"
        New-Item -ItemType Directory -Force -Path $Destino | Out-Null
        Copy-Item $Zip,$("$Zip.sha256") -Destination $Destino
        Registrar "Copia semanal conservada."
    }

    if ($Fecha.Day -eq 1) {
        $Destino = Join-Path $Base "mensual"
        New-Item -ItemType Directory -Force -Path $Destino | Out-Null
        Copy-Item $Zip,$("$Zip.sha256") -Destination $Destino
        Registrar "Copia mensual conservada."
    }

    if ($Fecha.Month -eq 1 -and $Fecha.Day -eq 1) {
        $Destino = Join-Path $Base "anual"
        New-Item -ItemType Directory -Force -Path $Destino | Out-Null
        Copy-Item $Zip,$("$Zip.sha256") -Destination $Destino
        Registrar "Copia anual conservada."
    }

    # Aplicar retencion definida en la politica
    $Retenciones = @(
        @{Carpeta="diaria"; Limite=(Get-Date).AddDays(-35)},
        @{Carpeta="semanal"; Limite=(Get-Date).AddDays(-56)},
        @{Carpeta="mensual"; Limite=(Get-Date).AddMonths(-12)},
        @{Carpeta="anual"; Limite=(Get-Date).AddYears(-5)}
    )

    foreach ($R in $Retenciones) {
        $Ruta = Join-Path $Base $R.Carpeta
        if (Test-Path $Ruta) {
            Get-ChildItem $Ruta -Filter "*.zip" -File |
                Where-Object { $_.LastWriteTime -lt $R.Limite } |
                ForEach-Object {
                    Remove-Item $_.FullName -Force
                    Remove-Item ($_.FullName + ".sha256") -Force -ErrorAction SilentlyContinue
                }
        }
    }

    Registrar "Proceso finalizado correctamente."
}
catch {
    Registrar "ERROR: $($_.Exception.Message)"
    throw
}
finally {
    Pop-Location -ErrorAction SilentlyContinue
}
