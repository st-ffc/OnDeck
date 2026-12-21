<#
.SYNOPSIS
  OnDeck Windows SD Card Flasher & Zero-Touch Raspberry Pi Provisioner.
  PowerShell 5.1+ (Windows 10 / 11). Run via Launch-OnDeck-Provisioner.cmd (auto-elevates).
#>
param(
    [string]$ImagePath = "",
    [int]$DiskNumber = -1,
    [switch]$ConfigOnly,
    [switch]$NoGui
)

$ErrorActionPreference = "Stop"
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$PayloadDir = Join-Path $ScriptDir "payload"
$BootfsPayload = Join-Path $PayloadDir "bootfs"
$ConfigJsonPath = Join-Path $PayloadDir "provision-config.json"
$CacheRoot = Join-Path $env:LOCALAPPDATA "OnDeckProvisioner\images"

if (-not (Test-Path $ConfigJsonPath)) {
    throw "Missing payload\provision-config.json. Extract the entire ZIP bundle before launching."
}
if (-not (Test-Path $BootfsPayload)) {
    throw "Missing payload\bootfs directory. Extract the entire ZIP bundle before launching."
}
$Meta = Get-Content -Path $ConfigJsonPath -Raw -Encoding UTF8 | ConvertFrom-Json

# ------------------------------------------------------------------------------
# Tool Detection & Official OS Image Resolution
# ------------------------------------------------------------------------------
function Find-RpiImager {
    $candidates = @(
        (Join-Path $env:ProgramFiles "Raspberry Pi Ltd\Imager\rpi-imager.exe"),
        (Join-Path $env:ProgramFiles "Raspberry Pi Imager\rpi-imager.exe"),
        (Join-Path ${env:ProgramFiles(x86)} "Raspberry Pi Ltd\Imager\rpi-imager.exe"),
        (Join-Path ${env:ProgramFiles(x86)} "Raspberry Pi Imager\rpi-imager.exe"),
        (Join-Path $env:LOCALAPPDATA "Programs\Raspberry Pi Imager\rpi-imager.exe")
    )
    foreach ($c in $candidates) {
        if ($c -and (Test-Path $c)) { return $c }
    }
    $cmd = Get-Command "rpi-imager.exe" -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    return $null
}

function Find-XzExtractor {
    $cands7z = @(
        (Join-Path $env:ProgramFiles "7-Zip\7z.exe"),
        (Join-Path ${env:ProgramFiles(x86)} "7-Zip\7z.exe")
    )
    foreach ($c in $cands7z) { if ($c -and (Test-Path $c)) { return @{ Type = "7z"; Path = $c } } }
    $cmd7z = Get-Command "7z.exe" -ErrorAction SilentlyContinue
    if ($cmd7z) { return @{ Type = "7z"; Path = $cmd7z.Source } }

    $candsXz = @(
        (Join-Path $env:ProgramFiles "Git\usr\bin\xz.exe"),
        (Join-Path ${env:ProgramFiles(x86)} "Git\usr\bin\xz.exe")
    )
    foreach ($c in $candsXz) { if ($c -and (Test-Path $c)) { return @{ Type = "xz"; Path = $c } } }
    $cmdXz = Get-Command "xz.exe" -ErrorAction SilentlyContinue
    if ($cmdXz) { return @{ Type = "xz"; Path = $cmdXz.Source } }

    $cmdPy = Get-Command "python.exe" -ErrorAction SilentlyContinue
    if ($cmdPy -and ($cmdPy.Source -notmatch "\\WindowsApps\\python\.exe$")) {
        try {
            $p = Start-Process -FilePath $cmdPy.Source -ArgumentList @("-c", "import lzma") -Wait -PassThru -NoNewWindow
            if ($p.ExitCode -eq 0) {
                return @{ Type = "python"; Path = $cmdPy.Source }
            }
        } catch {}
    }
    return $null
}

function Resolve-RpiOsImageInfo {
    param([string]$Flavor) # "bookworm" | "trixie"
    $fallbackUrl = if ($Flavor -eq "trixie") {
        "https://downloads.raspberrypi.com/raspios_lite_arm64_latest"
    } else {
        "https://downloads.raspberrypi.com/raspios_oldstable_lite_arm64_latest"
    }
    $fallbackName = if ($Flavor -eq "trixie") {
        "raspios-trixie-arm64-lite.img.xz"
    } else {
        "raspios-bookworm-arm64-lite.img.xz"
    }
    try {
        $json = Invoke-RestMethod -Uri "https://downloads.raspberrypi.com/os_list_imagingutility_v4.json" -TimeoutSec 12
        $matches = New-Object System.Collections.Generic.List[object]
        $walk = $null
        $walk = {
            param($items)
            foreach ($it in $items) {
                if ($it.subitems) { & $walk $it.subitems }
                elseif ($it.url -and $it.name -match "Lite" -and $it.name -match "64-bit" -and $it.name -match "Raspberry Pi OS") {
                    if ($Flavor -eq "bookworm" -and $it.url -match "oldstable|bookworm") { $matches.Add($it) }
                    elseif ($Flavor -eq "trixie" -and $it.url -match "trixie|raspios_lite_arm64/images") { $matches.Add($it) }
                }
            }
        }
        & $walk $json.os_list
        if ($matches.Count -gt 0) {
            $picked = $matches[0]
            $fname = Split-Path -Leaf ([uri]$picked.url).LocalPath
            return @{
                Name = $picked.name
                Url = $picked.url
                FileName = $fname
                DownloadSize = [int64]($picked.image_download_size)
                Sha256 = [string]($picked.image_download_sha256)
            }
        }
    } catch {}
    return @{
        Name = "Raspberry Pi OS Lite (64-bit, $Flavor)"
        Url = $fallbackUrl
        FileName = $fallbackName
        DownloadSize = 0
        Sha256 = ""
    }
}

function Test-ImageIntegrity {
    param([string]$Path, [string]$ExpectedSha, [int64]$ExpectedSize)
    if (-not (Test-Path $Path)) { return $false }
    $fi = Get-Item $Path
    if ($fi.Length -le 100MB) { return $false }
    if ($ExpectedSize -gt 0 -and $fi.Length -ne $ExpectedSize) { return $false }
    if ($ExpectedSha -and $ExpectedSha.Trim().Length -eq 64) {
        $got = (Get-FileHash -Path $Path -Algorithm SHA256).Hash.ToLowerInvariant()
        if ($got -ne $ExpectedSha.Trim().ToLowerInvariant()) { return $false }
    }
    return $true
}

function Ensure-OsImageDownloaded {
    param([string]$Flavor, [scriptblock]$Log, [scriptblock]$Progress)
    New-Item -ItemType Directory -Force -Path $CacheRoot | Out-Null
    & $Log "Resolving official Raspberry Pi OS Lite ($Flavor, 64-bit) download URL..."
    $info = Resolve-RpiOsImageInfo -Flavor $Flavor
    $dest = Join-Path $CacheRoot $info.FileName
    if (Test-ImageIntegrity -Path $dest -ExpectedSha $info.Sha256 -ExpectedSize $info.DownloadSize) {
        & $Log "Using verified cached image: $dest"
        & $Progress 100 "Cached image ready"
        return $dest
    }
    $tmp = "$dest.part"
    if (Test-Path $tmp) { Remove-Item $tmp -Force }
    & $Log "Downloading $($info.Name) from $($info.Url) ..."
    $req = [System.Net.HttpWebRequest]::Create($info.Url)
    $req.Timeout = 30000
    $req.ReadWriteTimeout = 60000
    $req.AllowAutoRedirect = $true
    $ok = $false
    try {
        $resp = $req.GetResponse()
        try {
            $total = $resp.ContentLength
            if ($total -le 0 -and $info.DownloadSize -gt 0) { $total = $info.DownloadSize }
            $inStream = $resp.GetResponseStream()
            $outStream = [System.IO.File]::Create($tmp)
            try {
                $buf = New-Object byte[] (1MB)
                $readTotal = [int64]0
                $sw = [System.Diagnostics.Stopwatch]::StartNew()
                $lastTick = 0
                while (($n = $inStream.Read($buf, 0, $buf.Length)) -gt 0) {
                    $outStream.Write($buf, 0, $n)
                    $readTotal += $n
                    if (($sw.ElapsedMilliseconds - $lastTick) -ge 250) {
                        $lastTick = $sw.ElapsedMilliseconds
                        $mb = [math]::Round($readTotal / 1MB, 1)
                        $rate = if ($sw.Elapsed.TotalSeconds -gt 0) { [math]::Round(($readTotal / 1MB) / $sw.Elapsed.TotalSeconds, 1) } else { 0 }
                        if ($total -gt 0) {
                            $pct = [math]::Min(99, [int](($readTotal * 100) / $total))
                            $totMb = [math]::Round($total / 1MB, 1)
                            & $Progress $pct "Downloading $mb / $totMb MB ($rate MB/s)"
                        } else {
                            & $Progress 0 "Downloading $mb MB ($rate MB/s)"
                        }
                    }
                }
            } finally {
                $outStream.Close()
                $inStream.Close()
            }
        } finally {
            $resp.Close()
        }
        if (-not (Test-ImageIntegrity -Path $tmp -ExpectedSha $info.Sha256 -ExpectedSize $info.DownloadSize)) {
            throw "Downloaded image failed size or SHA-256 integrity check."
        }
        Move-Item -Path $tmp -Destination $dest -Force
        $ok = $true
    } finally {
        if (-not $ok -and (Test-Path $tmp)) {
            Remove-Item $tmp -Force -ErrorAction SilentlyContinue
        }
    }
    & $Progress 100 "Download complete & verified"
    & $Log "Saved verified image to cache: $dest"
    return $dest
}

# ------------------------------------------------------------------------------
# Removable SD Card Safety Enumeration
# ------------------------------------------------------------------------------
function Get-SafeRemovableDisks {
    $osDrive = ($env:SystemDrive).TrimEnd(":")
    $sysDiskNums = @()
    try {
        $sysPart = Get-Partition -DriveLetter $osDrive -ErrorAction SilentlyContinue
        if ($sysPart) { $sysDiskNums += $sysPart.DiskNumber }
    } catch {}

    $disks = Get-Disk | Where-Object {
        (-not $_.IsSystem) -and
        (-not $_.IsBoot) -and
        (-not $_.IsOffline) -and
        ($sysDiskNums -notcontains $_.Number) -and
        ($_.Size -ge 512MB) -and
        ([string]$_.OperationalStatus -notmatch "No Media") -and
        (($_.BusType -in @("USB", "SD", "MMC")) -or ($_.MediaType -match "Removable"))
    } | Sort-Object Number

    $out = @()
    foreach ($d in $disks) {
        $letters = @()
        try {
            $letters = Get-Partition -DiskNumber $d.Number -ErrorAction SilentlyContinue |
                Where-Object { $_.DriveLetter } |
                ForEach-Object { "$($_.DriveLetter):" }
        } catch {}
        $letterTxt = if ($letters.Count -gt 0) { " [$($letters -join ', ')]" } else { "" }
        $sizeGb = [math]::Round($d.Size / 1GB, 1)
        $out += [PSCustomObject]@{
            Number = $d.Number
            UniqueId = [string]$d.UniqueId
            FriendlyName = $d.FriendlyName
            SizeBytes = [int64]$d.Size
            SizeGb = $sizeGb
            BusType = [string]$d.BusType
            DriveLetters = $letters
            Label = "Disk $($d.Number) ($sizeGb GB)$letterTxt - $($d.FriendlyName) ($($d.BusType))"
        }
    }
    return $out
}

function Assert-TargetDiskSafe {
    param([int]$TargetDiskNum, [string]$ExpectedUniqueId = "", [int64]$ExpectedSizeBytes = 0)
    $safe = Get-SafeRemovableDisks | Where-Object { $_.Number -eq $TargetDiskNum } | Select-Object -First 1
    if (-not $safe) {
        throw "Disk $TargetDiskNum is not a safe online removable drive. Aborting to prevent data loss."
    }
    if ($ExpectedUniqueId -and $safe.UniqueId -ne $ExpectedUniqueId) {
        throw "Disk $TargetDiskNum identity changed during operation (expected UniqueId '$ExpectedUniqueId', got '$($safe.UniqueId)'). Aborting."
    }
    if ($ExpectedSizeBytes -gt 0 -and $safe.SizeBytes -ne $ExpectedSizeBytes) {
        throw "Disk $TargetDiskNum capacity changed during operation (expected $ExpectedSizeBytes bytes, got $($safe.SizeBytes)). Aborting."
    }
    return $safe
}

# ------------------------------------------------------------------------------
# Native C# Win32 Raw Disk Writer (Lock/Dismount, Write-Through, Eject)
# ------------------------------------------------------------------------------
$RawDiskCs = @"
using System;
using System.IO;
using System.Runtime.InteropServices;
using Microsoft.Win32.SafeHandles;

public static class OnDeckRawDisk {
    private const uint GENERIC_READ = 0x80000000;
    private const uint GENERIC_WRITE = 0x40000000;
    private const uint FILE_SHARE_READ = 0x00000001;
    private const uint FILE_SHARE_WRITE = 0x00000002;
    private const uint OPEN_EXISTING = 3;
    private const uint FILE_FLAG_WRITE_THROUGH = 0x80000000;
    private const uint FSCTL_LOCK_VOLUME = 0x00090018;
    private const uint FSCTL_DISMOUNT_VOLUME = 0x00090020;
    private const uint FSCTL_UNLOCK_VOLUME = 0x0009001C;
    private const uint IOCTL_STORAGE_EJECT_MEDIA = 0x002D4808;
    private const uint IOCTL_DISK_UPDATE_PROPERTIES = 0x00070140;

    [DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
    public static extern SafeFileHandle CreateFileW(
        string lpFileName, uint dwDesiredAccess, uint dwShareMode,
        IntPtr lpSecurityAttributes, uint dwCreationDisposition,
        uint dwFlagsAndAttributes, IntPtr hTemplateFile);

    [DllImport("kernel32.dll", SetLastError = true)]
    public static extern bool WriteFile(
        SafeFileHandle hFile, byte[] lpBuffer, uint nNumberOfBytesToWrite,
        out uint lpNumberOfBytesWritten, IntPtr lpOverlapped);

    [DllImport("kernel32.dll", SetLastError = true)]
    public static extern bool SetFilePointerEx(
        SafeFileHandle hFile, long liDistanceToMove,
        out long lpNewFilePointer, uint dwMoveMethod);

    [DllImport("kernel32.dll", SetLastError = true)]
    public static extern bool FlushFileBuffers(SafeFileHandle hFile);

    [DllImport("kernel32.dll", SetLastError = true)]
    public static extern bool DeviceIoControl(
        SafeFileHandle hDevice, uint dwIoControlCode,
        IntPtr lpInBuffer, uint nInBufferSize,
        IntPtr lpOutBuffer, uint nOutBufferSize,
        out uint lpBytesReturned, IntPtr lpOverlapped);

    public static SafeFileHandle OpenVolume(char driveLetter) {
        return OpenVolumePath(@"\\.\" + driveLetter + ":");
    }

    public static SafeFileHandle OpenVolumePath(string volumePath) {
        string path = volumePath.TrimEnd('\\');
        var h = CreateFileW(path, GENERIC_READ | GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE,
            IntPtr.Zero, OPEN_EXISTING, 0, IntPtr.Zero);
        if (h.IsInvalid) return null;
        return h;
    }

    public static bool LockAndDismount(SafeFileHandle h) {
        uint ret;
        bool locked = DeviceIoControl(h, FSCTL_LOCK_VOLUME, IntPtr.Zero, 0, IntPtr.Zero, 0, out ret, IntPtr.Zero);
        bool dismounted = DeviceIoControl(h, FSCTL_DISMOUNT_VOLUME, IntPtr.Zero, 0, IntPtr.Zero, 0, out ret, IntPtr.Zero);
        return locked && dismounted;
    }

    public static void Unlock(SafeFileHandle h) {
        uint ret;
        DeviceIoControl(h, FSCTL_UNLOCK_VOLUME, IntPtr.Zero, 0, IntPtr.Zero, 0, out ret, IntPtr.Zero);
    }

    public static void UpdateDiskProperties(SafeFileHandle h) {
        uint ret;
        DeviceIoControl(h, IOCTL_DISK_UPDATE_PROPERTIES, IntPtr.Zero, 0, IntPtr.Zero, 0, out ret, IntPtr.Zero);
    }

    public static bool EjectVolume(char driveLetter) {
        using (var h = OpenVolume(driveLetter)) {
            if (h == null || h.IsInvalid) return false;
            LockAndDismount(h);
            uint ret;
            return DeviceIoControl(h, IOCTL_STORAGE_EJECT_MEDIA, IntPtr.Zero, 0, IntPtr.Zero, 0, out ret, IntPtr.Zero);
        }
    }

    public static SafeFileHandle OpenPhysicalDiskWrite(int diskNumber) {
        string path = @"\\.\PhysicalDrive" + diskNumber;
        var h = CreateFileW(path, GENERIC_READ | GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE,
            IntPtr.Zero, OPEN_EXISTING, FILE_FLAG_WRITE_THROUGH, IntPtr.Zero);
        if (h.IsInvalid) {
            int err = Marshal.GetLastWin32Error();
            throw new IOException("Failed to open " + path + " (Win32 error " + err + "). Run as Administrator.");
        }
        return h;
    }

    private static void WriteAllAligned(SafeFileHandle diskHandle, byte[] buf, int count, long offset) {
        int sent = 0;
        while (sent < count) {
            uint chunk = (uint)(count - sent);
            byte[] slice = buf;
            if (sent != 0) {
                slice = new byte[chunk];
                Buffer.BlockCopy(buf, sent, slice, 0, (int)chunk);
            }
            uint written = 0;
            if (!WriteFile(diskHandle, slice, chunk, out written, IntPtr.Zero)) {
                int err = Marshal.GetLastWin32Error();
                throw new IOException("WriteFile failed at byte offset " + (offset + sent) + " (Win32 error " + err + "). Verify the SD card write-protect switch is off and no Explorer/antivirus window is holding the card open.");
            }
            if (written == 0) {
                throw new IOException("WriteFile wrote 0 bytes at offset " + (offset + sent) + ".");
            }
            sent += (int)written;
        }
    }

    public static void WriteStreamAligned(SafeFileHandle diskHandle, Stream source, long expectedBytes, Action<long, long, double> progressCb) {
        const int BUF_SIZE = 4 * 1024 * 1024;
        byte[] buffer = new byte[BUF_SIZE];
        byte[] sectorBuf = null;
        byte[] firstChunk = null;
        int firstLen = 0;
        long total = 0;
        var sw = System.Diagnostics.Stopwatch.StartNew();
        long lastTick = 0;
        while (true) {
            int filled = 0;
            while (filled < BUF_SIZE) {
                int n = source.Read(buffer, filled, BUF_SIZE - filled);
                if (n <= 0) break;
                filled += n;
            }
            if (filled == 0) break;
            byte[] writeBuf = buffer;
            int writeLen = filled;
            int rem = filled % 512;
            if (rem != 0) {
                int pad = filled + (512 - rem);
                if (sectorBuf == null || sectorBuf.Length < pad) sectorBuf = new byte[pad];
                Buffer.BlockCopy(buffer, 0, sectorBuf, 0, filled);
                Array.Clear(sectorBuf, filled, pad - filled);
                writeBuf = sectorBuf;
                writeLen = pad;
            }
            if (total == 0) {
                // Defer writing the first 4 MB (MBR + bootfs header) until EOF so Windows
                // cannot auto-mount bootfs mid-flash and block further raw writes.
                firstChunk = new byte[writeLen];
                firstLen = writeLen;
                Buffer.BlockCopy(writeBuf, 0, firstChunk, 0, writeLen);
                byte[] zeros = new byte[writeLen];
                WriteAllAligned(diskHandle, zeros, writeLen, 0);
            } else {
                WriteAllAligned(diskHandle, writeBuf, writeLen, total);
            }
            total += writeLen;
            if (progressCb != null && (sw.ElapsedMilliseconds - lastTick) >= 250) {
                lastTick = sw.ElapsedMilliseconds;
                double mbps = sw.Elapsed.TotalSeconds > 0 ? (total / 1048576.0) / sw.Elapsed.TotalSeconds : 0;
                progressCb(total, expectedBytes, mbps);
            }
        }
        if (firstChunk == null || total < 100L * 1024 * 1024) {
            throw new IOException("Image stream ended prematurely after " + total + " bytes; refusing to write partition table.");
        }
        long newPos = 0;
        if (!SetFilePointerEx(diskHandle, 0, out newPos, 0)) {
            int err = Marshal.GetLastWin32Error();
            throw new IOException("SetFilePointerEx(0) failed (Win32 error " + err + ").");
        }
        WriteAllAligned(diskHandle, firstChunk, firstLen, 0);
        if (!FlushFileBuffers(diskHandle)) {
            int err = Marshal.GetLastWin32Error();
            throw new IOException("FlushFileBuffers failed (Win32 error " + err + "). SD card write may be incomplete.");
        }
        if (progressCb != null) {
            double mbps = sw.Elapsed.TotalSeconds > 0 ? (total / 1048576.0) / sw.Elapsed.TotalSeconds : 0;
            progressCb(total, expectedBytes, mbps);
        }
    }
}
"@

Add-Type -TypeDefinition $RawDiskCs -Language CSharp | Out-Null
Add-Type -AssemblyName System.IO.Compression.FileSystem | Out-Null

# ------------------------------------------------------------------------------
# Flash Engines (rpi-imager CLI preferred, native Win32 raw writer fallback)
# ------------------------------------------------------------------------------
function Invoke-DiskpartScript {
    param([string[]]$Lines)
    $tmp = [System.IO.Path]::GetTempFileName()
    try {
        [System.IO.File]::WriteAllLines($tmp, $Lines, (New-Object System.Text.UTF8Encoding($false)))
        $psi = New-Object System.Diagnostics.ProcessStartInfo
        $psi.FileName = "diskpart.exe"
        $psi.Arguments = "/s `"$tmp`""
        $psi.RedirectStandardOutput = $true
        $psi.RedirectStandardError = $true
        $psi.UseShellExecute = $false
        $psi.CreateNoWindow = $true
        $p = [System.Diagnostics.Process]::Start($psi)
        $out = $p.StandardOutput.ReadToEnd()
        $err = $p.StandardError.ReadToEnd()
        $p.WaitForExit()
        return @{ ExitCode = $p.ExitCode; Output = ($out + "`n" + $err).Trim() }
    } finally {
        if (Test-Path $tmp) { Remove-Item $tmp -Force -ErrorAction SilentlyContinue }
    }
}

function Invoke-FlashDisk {
    param(
        [string]$ImgFile,
        [int]$TargetDiskNum,
        [string]$ExpectedUniqueId = "",
        [int64]$ExpectedSizeBytes = 0,
        [scriptblock]$Log,
        [scriptblock]$Progress
    )
    # Mandatory TOCTOU safety re-check BEFORE either flash engine touches the disk
    [void](Assert-TargetDiskSafe -TargetDiskNum $TargetDiskNum -ExpectedUniqueId $ExpectedUniqueId -ExpectedSizeBytes $ExpectedSizeBytes)

    $imager = Find-RpiImager
    if ($imager) {
        & $Log "Using Raspberry Pi Imager CLI: $imager"
        & $Progress 10 "Flashing via Raspberry Pi Imager (please wait)..."
        $phys = "\\.\PhysicalDrive$TargetDiskNum"
        $p = Start-Process -FilePath $imager -ArgumentList @("--cli", "--disable-telemetry", "--disable-eject", "`"$ImgFile`"", "`"$phys`"") -Wait -PassThru -NoNewWindow
        if ($p.ExitCode -ne 0) {
            throw "rpi-imager.exe exited with code $($p.ExitCode)."
        }
        & $Progress 100 "Flashing complete"
        return
    }

    & $Log "rpi-imager.exe not detected; using built-in raw Win32 disk writer."
    $ext = [System.IO.Path]::GetExtension($ImgFile).ToLowerInvariant()
    $xzTool = $null
    if ($ext -eq ".xz") {
        $xzTool = Find-XzExtractor
        if (-not $xzTool) {
            throw "Cannot decompress .img.xz without Raspberry Pi Imager, 7-Zip, Git xz.exe, or Python with lzma. Click 'Install Raspberry Pi Imager (winget)' or provide an uncompressed .img file."
        }
        & $Log "Decompressing .img.xz stream via $($xzTool.Type): $($xzTool.Path)"
    }

    # Clean old partitions with diskpart FIRST (without holding volume locks)
    & $Log "Cleaning existing partitions on Disk $TargetDiskNum via diskpart..."
    $dp = Invoke-DiskpartScript -Lines @(
        "select disk $TargetDiskNum",
        "attributes disk clear readonly",
        "clean"
    )
    if ($dp.ExitCode -ne 0) {
        throw "diskpart clean failed on Disk $TargetDiskNum (exit $($dp.ExitCode)): $($dp.Output)"
    }

    $diskObj = Get-Disk -Number $TargetDiskNum -ErrorAction SilentlyContinue
    if ($diskObj -and $diskObj.IsReadOnly) {
        throw "Disk $TargetDiskNum is still read-only. Check the physical write-protect lock switch on your SD card or adapter."
    }

    Start-Sleep -Seconds 1
    try { Update-Disk -Number $TargetDiskNum -ErrorAction SilentlyContinue } catch {}

    # Lock & dismount any remaining volume handles before opening PhysicalDriveN
    $lockedHandles = New-Object System.Collections.Generic.List[object]
    try {
        $parts = Get-Partition -DiskNumber $TargetDiskNum -ErrorAction SilentlyContinue
        foreach ($pt in $parts) {
            $h = $null
            if ($pt.DriveLetter) {
                $h = [OnDeckRawDisk]::OpenVolume([char]$pt.DriveLetter)
            } elseif ($pt.AccessPaths) {
                $volPath = $pt.AccessPaths | Where-Object { $_ -like "\\?\Volume*" } | Select-Object -First 1
                if ($volPath) { $h = [OnDeckRawDisk]::OpenVolumePath($volPath) }
            }
            if ($h -and (-not $h.IsInvalid)) {
                [void][OnDeckRawDisk]::LockAndDismount($h)
                $lockedHandles.Add($h)
            }
        }

        $diskHandle = [OnDeckRawDisk]::OpenPhysicalDiskWrite($TargetDiskNum)
        try {
            $cb = {
                param($written, $expected, $mbps)
                $mbW = [math]::Round($written / 1MB, 0)
                $rate = [math]::Round($mbps, 1)
                if ($expected -gt 0) {
                    $pct = [math]::Min(99, [int](($written * 100) / $expected))
                    $mbT = [math]::Round($expected / 1MB, 0)
                    & $Progress $pct "Writing $mbW / $mbT MB ($rate MB/s)"
                } else {
                    & $Progress 0 "Writing $mbW MB ($rate MB/s)"
                }
            }
            $actionCb = [Action[long, long, double]]($cb.GetNewClosure())

            if ($ext -eq ".img") {
                $len = (Get-Item $ImgFile).Length
                $fs = [System.IO.File]::OpenRead($ImgFile)
                try { [OnDeckRawDisk]::WriteStreamAligned($diskHandle, $fs, $len, $actionCb) } finally { $fs.Dispose() }
            } elseif ($ext -eq ".gz") {
                $raw = [System.IO.File]::OpenRead($ImgFile)
                $gz = New-Object System.IO.Compression.GZipStream($raw, [System.IO.Compression.CompressionMode]::Decompress)
                try { [OnDeckRawDisk]::WriteStreamAligned($diskHandle, $gz, 0, $actionCb) } finally { $gz.Dispose(); $raw.Dispose() }
            } elseif ($ext -eq ".zip") {
                $zip = [System.IO.Compression.ZipFile]::OpenRead($ImgFile)
                try {
                    $entry = $zip.Entries | Where-Object { $_.Name -match "\.img$" } | Select-Object -First 1
                    if (-not $entry) { throw "No .img entry found inside $ImgFile" }
                    $es = $entry.Open()
                    try { [OnDeckRawDisk]::WriteStreamAligned($diskHandle, $es, [int64]$entry.Length, $actionCb) } finally { $es.Dispose() }
                } finally { $zip.Dispose() }
            } elseif ($ext -eq ".xz") {
                $psi = New-Object System.Diagnostics.ProcessStartInfo
                $psi.FileName = $xzTool.Path
                if ($xzTool.Type -eq "7z") {
                    $psi.Arguments = "x -so -bd `"$ImgFile`""
                } elseif ($xzTool.Type -eq "xz") {
                    $psi.Arguments = "-dc `"$ImgFile`""
                } else {
                    $psi.Arguments = "-c `"import lzma,shutil,sys; shutil.copyfileobj(lzma.open(sys.argv[1],'rb'), sys.stdout.buffer, 4*1024*1024)`" `"$ImgFile`""
                }
                $psi.RedirectStandardOutput = $true
                $psi.RedirectStandardError = $true
                $psi.UseShellExecute = $false
                $psi.CreateNoWindow = $true
                $proc = [System.Diagnostics.Process]::Start($psi)
                $stderrTask = $proc.StandardError.ReadToEndAsync()
                try {
                    [OnDeckRawDisk]::WriteStreamAligned($diskHandle, $proc.StandardOutput.BaseStream, 2800MB, $actionCb)
                    $proc.WaitForExit()
                    $errTxt = $stderrTask.GetAwaiter().GetResult()
                    if ($proc.ExitCode -ne 0) {
                        throw "XZ decompression failed (exit $($proc.ExitCode)): $errTxt"
                    }
                } finally {
                    if (-not $proc.HasExited) { try { $proc.Kill() } catch {} }
                    $proc.Dispose()
                }
            } else {
                throw "Unsupported image extension '$ext'. Use .img, .img.xz, .img.gz, or .zip."
            }
            [OnDeckRawDisk]::UpdateDiskProperties($diskHandle)
        } finally {
            $diskHandle.Dispose()
        }
    } finally {
        foreach ($h in $lockedHandles) {
            try { [OnDeckRawDisk]::Unlock($h); $h.Dispose() } catch {}
        }
    }

    & $Log "Refreshing partition table on Disk $TargetDiskNum..."
    [void](Invoke-DiskpartScript -Lines @("rescan"))
    Start-Sleep -Seconds 1
    try { Update-Disk -Number $TargetDiskNum -ErrorAction SilentlyContinue } catch {}
    & $Progress 100 "Raw image write complete"
}

# ------------------------------------------------------------------------------
# Bootfs Mounting, UTF-8 No-BOM LF Patching & Safe Eject
# ------------------------------------------------------------------------------
function Write-Utf8NoBomLf {
    param([string]$Path, [string]$Text)
    $lf = $Text -replace "`r`n", "`n" -replace "`r", "`n"
    $enc = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllText($Path, $lf, $enc)
}

function Inject-BootfsPayload {
    param(
        [int]$TargetDiskNum,
        [string]$ExpectedUniqueId = "",
        [int64]$ExpectedSizeBytes = 0,
        [scriptblock]$Log,
        [scriptblock]$Progress
    )
    [void](Assert-TargetDiskSafe -TargetDiskNum $TargetDiskNum -ExpectedUniqueId $ExpectedUniqueId -ExpectedSizeBytes $ExpectedSizeBytes)
    & $Progress 10 "Waiting for bootfs partition to mount..."
    $bootLetter = $null
    for ($i = 0; $i -lt 15; $i++) {
        try { Update-Disk -Number $TargetDiskNum -ErrorAction SilentlyContinue } catch {}
        $parts = Get-Partition -DiskNumber $TargetDiskNum -ErrorAction SilentlyContinue | Sort-Object PartitionNumber
        $fatPart = $parts | Where-Object { $_.PartitionNumber -eq 1 } | Select-Object -First 1
        if (-not $fatPart) {
            foreach ($p in $parts) {
                $v = Get-Volume -Partition $p -ErrorAction SilentlyContinue
                if ($v -and $v.FileSystemType -match "FAT") { $fatPart = $p; break }
            }
        }
        if ($fatPart) {
            if (-not $fatPart.DriveLetter) {
                try {
                    Add-PartitionAccessPath -DiskNumber $TargetDiskNum -PartitionNumber $fatPart.PartitionNumber -AssignDriveLetter -ErrorAction SilentlyContinue | Out-Null
                    Start-Sleep -Seconds 1
                    $fatPart = Get-Partition -DiskNumber $TargetDiskNum -PartitionNumber $fatPart.PartitionNumber -ErrorAction SilentlyContinue
                } catch {}
            }
            if ($fatPart.DriveLetter) {
                $cand = "$($fatPart.DriveLetter):\"
                if (Test-Path (Join-Path $cand "cmdline.txt")) {
                    $bootLetter = [string]$fatPart.DriveLetter
                    break
                }
            }
        }
        Start-Sleep -Seconds 1
    }

    if (-not $bootLetter) {
        throw "Could not mount bootfs (FAT32 partition with cmdline.txt) on Disk $TargetDiskNum."
    }
    $bootRoot = "${bootLetter}:\"
    & $Log "Mounted bootfs at $bootRoot"
    & $Progress 40 "Copying OnDeck zero-touch payload..."

    # Copy all files from payload\bootfs\ byte-for-byte
    $files = Get-ChildItem -Path $BootfsPayload -Recurse -File
    foreach ($f in $files) {
        $rel = $f.FullName.Substring($BootfsPayload.Length).TrimStart("\", "/")
        $dest = Join-Path $bootRoot $rel
        $destDir = Split-Path -Parent $dest
        if (-not (Test-Path $destDir)) { New-Item -ItemType Directory -Force -Path $destDir | Out-Null }
        [System.IO.File]::Copy($f.FullName, $dest, $true)
    }
    & $Log "Copied $($files.Count) payload files to $bootRoot"

    # Patch cmdline.txt (single line, UTF-8 no BOM, Unix LF)
    $cmdlinePath = Join-Path $bootRoot "cmdline.txt"
    $cmdline = ([System.IO.File]::ReadAllText($cmdlinePath) -replace "`r|`n", " ").Trim()
    $tokens = @(
        "systemd.run=/boot/firmware/firstrun.sh",
        "systemd.run_success_action=reboot",
        "systemd.unit=kernel-command-line.target"
    )
    foreach ($tok in $tokens) {
        if ($cmdline -notmatch [regex]::Escape($tok)) {
            $cmdline = "$cmdline $tok"
        }
    }
    Write-Utf8NoBomLf -Path $cmdlinePath -Text ($cmdline + "`n")
    & $Log "Patched cmdline.txt with first-run hook."

    # Ensure dtoverlay=disable-bt in config.txt
    $configPath = Join-Path $bootRoot "config.txt"
    if (Test-Path $configPath) {
        $cfgTxt = [System.IO.File]::ReadAllText($configPath)
        if ($cfgTxt -notmatch "(?m)^\s*dtoverlay=disable-bt\s*$") {
            $cfgTxt = ($cfgTxt.TrimEnd() + "`n`n# OnDeck: disable Bluetooth to avoid 2.4GHz RF interference`ndtoverlay=disable-bt`n")
            Write-Utf8NoBomLf -Path $configPath -Text $cfgTxt
            & $Log "Added dtoverlay=disable-bt to config.txt."
        }
    }

    & $Progress 85 "Flushing cache & ejecting SD card..."
    try { Write-VolumeCache -DriveLetter $bootLetter -ErrorAction SilentlyContinue } catch {}
    Start-Sleep -Milliseconds 600
    $ejected = [OnDeckRawDisk]::EjectVolume([char]$bootLetter)
    if (-not $ejected) {
        try {
            $shell = New-Object -ComObject Shell.Application
            $driveItem = $shell.Namespace(17).ParseName("${bootLetter}:")
            if ($driveItem) { $driveItem.InvokeVerb("Eject") }
        } catch {}
    }
    & $Log "SD card flushed & ejected safely."
    & $Progress 100 "Ready to boot!"
}

# ------------------------------------------------------------------------------
# Optional Headless CLI Mode (-NoGui)
# ------------------------------------------------------------------------------
if ($NoGui) {
    $logFn = { param($m) Write-Host "[OnDeck] $m" }
    $progFn = { param($pct, $lbl) Write-Host ("  [{0,3}%] {1}" -f $pct, $lbl) }
    if ($DiskNumber -lt 0) { throw "Specify -DiskNumber when using -NoGui." }
    $safe = Get-SafeRemovableDisks | Where-Object { $_.Number -eq $DiskNumber } | Select-Object -First 1
    if (-not $safe) { throw "Disk $DiskNumber is not a safe removable drive." }
    if (-not $ConfigOnly) {
        $img = if ($ImagePath) { $ImagePath } else { Ensure-OsImageDownloaded -Flavor "bookworm" -Log $logFn -Progress $progFn }
        Invoke-FlashDisk -ImgFile $img -TargetDiskNum $DiskNumber -Log $logFn -Progress $progFn
    }
    Inject-BootfsPayload -TargetDiskNum $DiskNumber -Log $logFn -Progress $progFn
    Write-Host "[OK] SD card ready! Insert into $($Meta.name) and power on."
    exit 0
}

# ------------------------------------------------------------------------------
# WinForms GUI Mode (OnDeck Light Theme)
# ------------------------------------------------------------------------------
Add-Type -AssemblyName System.Windows.Forms | Out-Null
Add-Type -AssemblyName System.Drawing | Out-Null
[System.Windows.Forms.Application]::EnableVisualStyles()

$Orange = [System.Drawing.Color]::FromArgb(239, 108, 34)
$Bg = [System.Drawing.Color]::FromArgb(245, 246, 248)
$Surface = [System.Drawing.Color]::White
$TextDark = [System.Drawing.Color]::FromArgb(31, 41, 55)
$TextMuted = [System.Drawing.Color]::FromArgb(107, 114, 128)
$Border = [System.Drawing.Color]::FromArgb(229, 231, 235)

$form = New-Object System.Windows.Forms.Form
$form.Text = "OnDeck Raspberry Pi Provisioner - $($Meta.name)"
$form.Size = New-Object System.Drawing.Size(680, 650)
$form.StartPosition = "CenterScreen"
$form.BackColor = $Bg
$form.FormBorderStyle = "FixedDialog"
$form.MaximizeBox = $false
$form.Font = New-Object System.Drawing.Font("Segoe UI", 9.5)

# Header Bar
$header = New-Object System.Windows.Forms.Panel
$header.Dock = "Top"
$header.Height = 64
$header.BackColor = $Surface
$form.Controls.Add($header)

$accent = New-Object System.Windows.Forms.Panel
$accent.Location = New-Object System.Drawing.Point(0, 62)
$accent.Size = New-Object System.Drawing.Size(680, 2)
$accent.BackColor = $Orange
$header.Controls.Add($accent)

$titleLbl = New-Object System.Windows.Forms.Label
$titleLbl.Text = "OnDeck Pi SD Card Provisioner"
$titleLbl.Font = New-Object System.Drawing.Font("Segoe UI", 14, [System.Drawing.FontStyle]::Bold)
$titleLbl.ForeColor = $TextDark
$titleLbl.Location = New-Object System.Drawing.Point(20, 10)
$titleLbl.AutoSize = $true
$header.Controls.Add($titleLbl)

$subLbl = New-Object System.Windows.Forms.Label
$subLbl.Text = "OnDeck - Zero-Touch Raspberry Pi 4B / 5 Imaging"
$subLbl.UseMnemonic = $false
$subLbl.ForeColor = $TextMuted
$subLbl.Location = New-Object System.Drawing.Point(22, 37)
$subLbl.AutoSize = $true
$header.Controls.Add($subLbl)

# Summary Card
$sumGroup = New-Object System.Windows.Forms.GroupBox
$sumGroup.Text = " Player Configuration (Embedded from OnDeck) "
$sumGroup.Location = New-Object System.Drawing.Point(20, 78)
$sumGroup.Size = New-Object System.Drawing.Size(624, 96)
$sumGroup.BackColor = $Surface
$form.Controls.Add($sumGroup)

$sumText = "Screen:  $($Meta.name)  (ID: $($Meta.screen_id))`r`n" +
           "Host:    $($Meta.hostname)   |   Network: $($Meta.network_summary)`r`n" +
           "Display: $($Meta.orientation) (rotate: $($Meta.rotation))   |   Server: $($Meta.server_url)"
$sumLbl = New-Object System.Windows.Forms.Label
$sumLbl.Text = $sumText
$sumLbl.Location = New-Object System.Drawing.Point(14, 24)
$sumLbl.Size = New-Object System.Drawing.Size(596, 62)
$sumLbl.Font = New-Object System.Drawing.Font("Consolas", 9.0)
$sumLbl.ForeColor = $TextDark
$sumGroup.Controls.Add($sumLbl)

# Step 1: OS Image
$imgGroup = New-Object System.Windows.Forms.GroupBox
$imgGroup.Text = " 1. Operating System Image "
$imgGroup.Location = New-Object System.Drawing.Point(20, 186)
$imgGroup.Size = New-Object System.Drawing.Size(624, 134)
$imgGroup.BackColor = $Surface
$form.Controls.Add($imgGroup)

$rbBookworm = New-Object System.Windows.Forms.RadioButton
$rbBookworm.Text = "Raspberry Pi OS Lite 64-bit (Bookworm - Recommended for Pi 4B & Pi 5)"
$rbBookworm.UseMnemonic = $false
$rbBookworm.Location = New-Object System.Drawing.Point(14, 24)
$rbBookworm.Size = New-Object System.Drawing.Size(580, 22)
$rbBookworm.Checked = $true
$imgGroup.Controls.Add($rbBookworm)

$rbTrixie = New-Object System.Windows.Forms.RadioButton
$rbTrixie.Text = "Raspberry Pi OS Lite 64-bit (Trixie - Latest)"
$rbTrixie.Location = New-Object System.Drawing.Point(14, 48)
$rbTrixie.Size = New-Object System.Drawing.Size(580, 22)
$imgGroup.Controls.Add($rbTrixie)

$rbLocal = New-Object System.Windows.Forms.RadioButton
$rbLocal.Text = "Local Image File (.img, .img.xz, .img.gz, .zip):"
$rbLocal.Location = New-Object System.Drawing.Point(14, 72)
$rbLocal.Size = New-Object System.Drawing.Size(280, 22)
$imgGroup.Controls.Add($rbLocal)

$txtImg = New-Object System.Windows.Forms.TextBox
$txtImg.Location = New-Object System.Drawing.Point(300, 71)
$txtImg.Size = New-Object System.Drawing.Size(222, 24)
$txtImg.Enabled = $false
$imgGroup.Controls.Add($txtImg)

$btnBrowse = New-Object System.Windows.Forms.Button
$btnBrowse.Text = "Browse..."
$btnBrowse.Location = New-Object System.Drawing.Point(528, 70)
$btnBrowse.Size = New-Object System.Drawing.Size(80, 26)
$btnBrowse.Enabled = $false
$imgGroup.Controls.Add($btnBrowse)

$chkConfigOnly = New-Object System.Windows.Forms.CheckBox
$chkConfigOnly.Text = "Skip flashing - inject OnDeck config onto an already-flashed Pi OS SD card"
$chkConfigOnly.Location = New-Object System.Drawing.Point(14, 102)
$chkConfigOnly.Size = New-Object System.Drawing.Size(590, 22)
$imgGroup.Controls.Add($chkConfigOnly)

$rbLocal.Add_CheckedChanged({
    $txtImg.Enabled = $rbLocal.Checked -and (-not $chkConfigOnly.Checked)
    $btnBrowse.Enabled = $rbLocal.Checked -and (-not $chkConfigOnly.Checked)
})
$chkConfigOnly.Add_CheckedChanged({
    $en = -not $chkConfigOnly.Checked
    $rbBookworm.Enabled = $en
    $rbTrixie.Enabled = $en
    $rbLocal.Enabled = $en
    $txtImg.Enabled = $en -and $rbLocal.Checked
    $btnBrowse.Enabled = $en -and $rbLocal.Checked
})
$btnBrowse.Add_Click({
    $dlg = New-Object System.Windows.Forms.OpenFileDialog
    $dlg.Filter = "Disk Images (*.img;*.img.xz;*.img.gz;*.zip)|*.img;*.xz;*.gz;*.zip|All files (*.*)|*.*"
    if ($dlg.ShowDialog() -eq "OK") { $txtImg.Text = $dlg.FileName }
})

# Step 2: Target SD Card
$diskGroup = New-Object System.Windows.Forms.GroupBox
$diskGroup.Text = " 2. Target Removable SD Card (System Disks Hidden) "
$diskGroup.Location = New-Object System.Drawing.Point(20, 330)
$diskGroup.Size = New-Object System.Drawing.Size(624, 68)
$diskGroup.BackColor = $Surface
$form.Controls.Add($diskGroup)

$cmbDisk = New-Object System.Windows.Forms.ComboBox
$cmbDisk.Location = New-Object System.Drawing.Point(14, 28)
$cmbDisk.Size = New-Object System.Drawing.Size(506, 26)
$cmbDisk.DropDownStyle = "DropDownList"
$diskGroup.Controls.Add($cmbDisk)

$btnRefresh = New-Object System.Windows.Forms.Button
$btnRefresh.Text = "Refresh"
$btnRefresh.Location = New-Object System.Drawing.Point(528, 27)
$btnRefresh.Size = New-Object System.Drawing.Size(80, 26)
$diskGroup.Controls.Add($btnRefresh)

# Progress & Log
$lblProg = New-Object System.Windows.Forms.Label
$lblProg.Text = "Ready."
$lblProg.Location = New-Object System.Drawing.Point(20, 410)
$lblProg.Size = New-Object System.Drawing.Size(624, 20)
$lblProg.ForeColor = $TextDark
$form.Controls.Add($lblProg)

$progBar = New-Object System.Windows.Forms.ProgressBar
$progBar.Location = New-Object System.Drawing.Point(20, 432)
$progBar.Size = New-Object System.Drawing.Size(624, 22)
$progBar.Minimum = 0
$progBar.Maximum = 100
$form.Controls.Add($progBar)

$txtLog = New-Object System.Windows.Forms.TextBox
$txtLog.Multiline = $true
$txtLog.ReadOnly = $true
$txtLog.ScrollBars = "Vertical"
$txtLog.Location = New-Object System.Drawing.Point(20, 464)
$txtLog.Size = New-Object System.Drawing.Size(624, 92)
$txtLog.BackColor = [System.Drawing.Color]::FromArgb(15, 23, 42)
$txtLog.ForeColor = [System.Drawing.Color]::FromArgb(226, 232, 240)
$txtLog.Font = New-Object System.Drawing.Font("Consolas", 8.5)
$form.Controls.Add($txtLog)

# Bottom Buttons
$btnImager = New-Object System.Windows.Forms.Button
$btnImager.Text = "Install Raspberry Pi Imager (winget)"
$btnImager.Location = New-Object System.Drawing.Point(20, 568)
$btnImager.Size = New-Object System.Drawing.Size(230, 34)
$form.Controls.Add($btnImager)

$btnFlash = New-Object System.Windows.Forms.Button
$btnFlash.Text = "Flash && Provision SD Card"
$btnFlash.Location = New-Object System.Drawing.Point(414, 568)
$btnFlash.Size = New-Object System.Drawing.Size(230, 34)
$btnFlash.BackColor = $Orange
$btnFlash.ForeColor = [System.Drawing.Color]::White
$btnFlash.FlatStyle = "Flat"
$btnFlash.Font = New-Object System.Drawing.Font("Segoe UI", 9.5, [System.Drawing.FontStyle]::Bold)
$form.Controls.Add($btnFlash)

$script:DiskList = @()
$script:IsFlashing = $false

$form.Add_FormClosing({
    param($sender, $e)
    if ($script:IsFlashing) {
        $e.Cancel = $true
        [System.Windows.Forms.MessageBox]::Show("Please wait for the SD card write operation to finish before closing.", "Operation in Progress", "OK", "Warning") | Out-Null
    }
})

function Append-Log {
    param([string]$Msg)
    $ts = (Get-Date).ToString("HH:mm:ss")
    $txtLog.AppendText("[$ts] $Msg`r`n")
    [System.Windows.Forms.Application]::DoEvents()
}

function Set-UiProgress {
    param([int]$Pct, [string]$Label)
    $progBar.Value = [math]::Max(0, [math]::Min(100, $Pct))
    $lblProg.Text = $Label
    [System.Windows.Forms.Application]::DoEvents()
}

function Refresh-Disks {
    $cmbDisk.Items.Clear()
    $script:DiskList = @(Get-SafeRemovableDisks)
    $autoIdx = -1
    for ($i = 0; $i -lt $script:DiskList.Count; $i++) {
        $d = $script:DiskList[$i]
        [void]$cmbDisk.Items.Add($d.Label)
        if ($autoIdx -lt 0 -and $d.SizeBytes -le 256GB) {
            $autoIdx = $i
        }
    }
    if ($cmbDisk.Items.Count -gt 0) {
        if ($autoIdx -ge 0) {
            $cmbDisk.SelectedIndex = $autoIdx
            $btnFlash.Enabled = $true
        } else {
            [void]$cmbDisk.Items.Insert(0, "(Only >256 GB USB drives detected - select manually to confirm)")
            $cmbDisk.SelectedIndex = 0
            $btnFlash.Enabled = $false
        }
    } else {
        [void]$cmbDisk.Items.Add("(No removable SD cards found - insert card and click Refresh)")
        $cmbDisk.SelectedIndex = 0
        $btnFlash.Enabled = $false
    }
}

$cmbDisk.Add_SelectedIndexChanged({
    if ($script:DiskList.Count -gt 0 -and $cmbDisk.SelectedIndex -ge 0) {
        $txt = [string]$cmbDisk.SelectedItem
        $btnFlash.Enabled = ($txt -notmatch "^\(")
    }
})

$btnRefresh.Add_Click({ Refresh-Disks })

$imagerNow = Find-RpiImager
$xzNow = Find-XzExtractor
if ($imagerNow) {
    $btnImager.Enabled = $false
    $btnImager.Text = "rpi-imager Ready"
    Append-Log "Flash engine: Raspberry Pi Imager CLI ($imagerNow)"
} elseif ($xzNow) {
    Append-Log "Flash engine: Built-in raw writer + $($xzNow.Type) ($($xzNow.Path))"
} else {
    Append-Log "Note: For .img.xz images, click 'Install Raspberry Pi Imager (winget)' or install 7-Zip."
}

$btnImager.Add_Click({
    $btnImager.Enabled = $false
    Append-Log "Installing Raspberry Pi Imager via winget..."
    try {
        Start-Process -FilePath "winget.exe" -ArgumentList @("install", "-e", "--id", "RaspberryPiFoundation.RaspberryPiImager", "--accept-package-agreements", "--accept-source-agreements") -Wait
        if (Find-RpiImager) {
            $btnImager.Text = "rpi-imager Ready"
            Append-Log "Raspberry Pi Imager installed successfully."
        } else {
            $btnImager.Enabled = $true
            Append-Log "winget finished, but rpi-imager.exe was not found. Restart the provisioner or install manually."
        }
    } catch {
        $btnImager.Enabled = $true
        Append-Log "winget install failed: $($_.Exception.Message)"
    }
})

$btnFlash.Add_Click({
    if ($script:DiskList.Count -eq 0 -or $cmbDisk.SelectedIndex -lt 0) { return }
    $selText = [string]$cmbDisk.SelectedItem
    if ($selText -match "^\(") { return }
    $offset = if ($cmbDisk.Items.Count -gt $script:DiskList.Count) { 1 } else { 0 }
    $listIdx = $cmbDisk.SelectedIndex - $offset
    if ($listIdx -lt 0 -or $listIdx -ge $script:DiskList.Count) { return }
    $target = $script:DiskList[$listIdx]
    $cfgOnly = $chkConfigOnly.Checked

    if (-not $cfgOnly) {
        $warn = "ALL DATA ON THIS REMOVABLE DRIVE WILL BE ERASED:`r`n`r`n" +
                "$($target.Label)`r`n`r`n" +
                "Continue flashing $($Meta.name)?"
        $ans = [System.Windows.Forms.MessageBox]::Show($warn, "Confirm SD Card Flash", "YesNo", "Warning")
        if ($ans -ne "Yes") { return }
    }

    $script:IsFlashing = $true
    $btnFlash.Enabled = $false
    $btnRefresh.Enabled = $false
    $btnImager.Enabled = $false
    try {
        if (-not $cfgOnly) {
            $img = $null
            if ($rbLocal.Checked) {
                $img = $txtImg.Text.Trim()
                if (-not $img -or -not (Test-Path $img)) { throw "Select a valid local image file first." }
            } else {
                $flavor = if ($rbTrixie.Checked) { "trixie" } else { "bookworm" }
                $img = Ensure-OsImageDownloaded -Flavor $flavor -Log ${function:Append-Log} -Progress ${function:Set-UiProgress}
            }
            Invoke-FlashDisk -ImgFile $img -TargetDiskNum $target.Number -ExpectedUniqueId $target.UniqueId -ExpectedSizeBytes $target.SizeBytes -Log ${function:Append-Log} -Progress ${function:Set-UiProgress}
        }
        Inject-BootfsPayload -TargetDiskNum $target.Number -ExpectedUniqueId $target.UniqueId -ExpectedSizeBytes $target.SizeBytes -Log ${function:Append-Log} -Progress ${function:Set-UiProgress}
        Append-Log "SUCCESS! Insert the SD card into the Raspberry Pi and power it on."
        Append-Log "First boot runs automatically (2-5 minutes) and registers with OnDeck."
        $cleanAns = [System.Windows.Forms.MessageBox]::Show(
            "SD card is ready for $($Meta.name)!`r`n`r`nInsert it into the Raspberry Pi and power it on. First boot takes ~2-5 minutes.`r`n`r`nDelete sensitive provisioning files in payload\bootfs\ now? (Recommended)",
            "OnDeck Provisioning Complete",
            "YesNo",
            "Information"
        )
        if ($cleanAns -eq "Yes") {
            try {
                Remove-Item -Path $BootfsPayload -Recurse -Force -ErrorAction Stop
                Append-Log "Removed payload\bootfs\ sensitive files."
            } catch {
                Append-Log "Note: Could not remove payload\bootfs\: $($_.Exception.Message)"
            }
        }
    } catch {
        Append-Log "ERROR: $($_.Exception.Message)"
        Set-UiProgress 0 "Failed - see log above."
        [System.Windows.Forms.MessageBox]::Show($_.Exception.Message, "Provisioning Error", "OK", "Error") | Out-Null
    } finally {
        $script:IsFlashing = $false
        $btnRefresh.Enabled = $true
        if (-not (Find-RpiImager)) { $btnImager.Enabled = $true }
        Refresh-Disks
    }
})

Refresh-Disks
[void]$form.ShowDialog()
