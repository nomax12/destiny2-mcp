# Destiny 2 MCP installer for Windows. Run it again to update.
#   irm https://raw.githubusercontent.com/nomax12/destiny2-mcp/main/install.ps1 | iex
# Optional: $env:DESTINY2_MCP_DIR (install folder), $env:DESTINY2_MCP_REF (branch)

& {
    $ErrorActionPreference = 'Stop'
    $ProgressPreference = 'SilentlyContinue'  # Windows PowerShell downloads far faster without the bar

    $repo = 'https://github.com/nomax12/destiny2-mcp'
    $ref = if ($env:DESTINY2_MCP_REF) { $env:DESTINY2_MCP_REF } else { 'main' }
    $dir = if ($env:DESTINY2_MCP_DIR) { $env:DESTINY2_MCP_DIR } else { Join-Path $HOME 'destiny2-mcp' }

    function Assert-Ok($what) { if ($LASTEXITCODE -ne 0) { throw "$what failed (exit code $LASTEXITCODE)." } }

    if ((Test-Path $dir) -and -not (Test-Path (Join-Path $dir 'server.py')) -and (Get-ChildItem $dir -Force)) {
        throw "$dir already exists and isn't a Destiny 2 MCP folder. Set `$env:DESTINY2_MCP_DIR to install elsewhere."
    }

    Write-Host "Installing Destiny 2 MCP to $dir"
    if (Test-Path (Join-Path $dir '.git')) {
        git -C $dir pull --ff-only
        if ($LASTEXITCODE -ne 0) { Write-Warning 'Could not update this copy. Continuing with the version you have.' }
    }
    elseif ((Get-Command git -ErrorAction SilentlyContinue) -and -not (Test-Path (Join-Path $dir 'server.py'))) {
        git clone --quiet --depth 1 --branch $ref "$repo.git" $dir
        Assert-Ok 'Download'
    }
    else {
        $tmp = Join-Path ([IO.Path]::GetTempPath()) "d2mcp-$([guid]::NewGuid().ToString('N').Substring(0, 8))"
        New-Item -ItemType Directory $tmp | Out-Null
        try {
            Invoke-WebRequest -UseBasicParsing "$repo/archive/$ref.zip" -OutFile (Join-Path $tmp 'src.zip')
            Expand-Archive (Join-Path $tmp 'src.zip') (Join-Path $tmp 'src')
            $src = (Get-ChildItem (Join-Path $tmp 'src'))[0].FullName
            # Copy file by file so an update merges into existing folders on every PowerShell version.
            foreach ($file in Get-ChildItem $src -Recurse -File -Force) {
                $target = Join-Path $dir $file.FullName.Substring($src.Length + 1)
                New-Item -ItemType Directory (Split-Path $target) -Force | Out-Null
                Copy-Item -LiteralPath $file.FullName -Destination $target -Force
            }
        }
        finally { Remove-Item $tmp -Recurse -Force }
    }

    # uv installs Python and the dependencies inside this folder's reach, without touching a system Python.
    $uv = (Get-Command uv -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1).Source
    if (-not $uv) {
        $tools = Join-Path $dir '.tools'
        $uv = Join-Path $tools 'uv.exe'
        if (-not (Test-Path $uv)) {
            Write-Host 'Downloading uv (manages Python for this tool)...'
            $env:UV_UNMANAGED_INSTALL = $tools
            try {
                powershell -NoProfile -ExecutionPolicy Bypass -Command 'irm https://github.com/astral-sh/uv/releases/latest/download/uv-installer.ps1 | iex'
                Assert-Ok 'uv download'
            }
            finally { Remove-Item Env:UV_UNMANAGED_INSTALL }
        }
    }

    $venv = Join-Path $dir '.venv'
    if (-not (Test-Path $venv)) {
        & $uv venv --quiet --python 3.12 $venv
        Assert-Ok 'Python setup'
    }
    & $uv pip install --quiet --python $venv -r (Join-Path $dir 'requirements.txt')
    Assert-Ok 'Dependency install (if Claude is open, quit it fully and try again)'

    & (Join-Path $venv 'Scripts\python.exe') (Join-Path $dir 'setup_wizard.py')
    if ($LASTEXITCODE -ne 0) { Write-Warning 'Setup did not finish. Run the same command again to continue.' }
}
