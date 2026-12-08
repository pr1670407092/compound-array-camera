$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$vivado = "G:\app\vivado2025.2\2025.2\Vivado\bin\vivado.bat"
& $vivado -mode batch -source build_downstream.tcl -nojournal -nolog *> build_ccl.log
if ($LASTEXITCODE -ne 0) { throw "Vivado build failed, see build_ccl.log" }
Get-Content build_ccl.log -Tail 25
