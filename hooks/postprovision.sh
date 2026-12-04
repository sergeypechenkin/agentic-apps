#!/bin/sh
# azd postprovision (posix): delegates to the PowerShell hook (pwsh required).
exec pwsh -File "$(dirname "$0")/postprovision.ps1"
