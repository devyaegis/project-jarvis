# Adds Jarvis to the Windows Start menu like any other app ("Jarvis", with its icon and its own taskbar button).
# Jarvis itself runs on the Linux PC; on Windows this is for a Jarvis you reach some other way (JARVIS_AI_CMD).
# Needs a Python with PySide6 (Qt WebEngine): this folder's .venv, the Adobo Suite's, or -Python <path to pythonw.exe>.
#   powershell -ExecutionPolicy Bypass -File make-shortcuts.ps1            add or update the shortcut
#   powershell -ExecutionPolicy Bypass -File make-shortcuts.ps1 -Remove    take it away again
param([switch]$Remove, [string]$Python = "")
$ErrorActionPreference = "Stop"
$Repo = $PSScriptRoot
$Link = Join-Path ([Environment]::GetFolderPath("Programs")) "Jarvis.lnk"

if ($Remove) {
    Remove-Item -Force $Link -ErrorAction SilentlyContinue
    Write-Host "Removed the Jarvis shortcut."
    exit 0
}

if (-not $Python) {
    $candidates = @((Join-Path $Repo ".venv\Scripts\pythonw.exe"),
                    (Join-Path (Split-Path $Repo) "Adobo-Suite\.venv\Scripts\pythonw.exe"))
    foreach ($c in $candidates) {
        if (Test-Path $c) {
            & ($c -replace "pythonw.exe$", "python.exe") -c "import PySide6.QtWebEngineWidgets" 2>$null
            if ($LASTEXITCODE -eq 0) { $Python = $c; break }
        }
    }
}
if (-not $Python) { Write-Host "No Python with PySide6 found: make one with  py -m venv .venv; .venv\Scripts\pip install PySide6"; exit 1 }

# A shortcut that also carries the app's taskbar ID (Jarvis.App, as in app/jarvis_app.py), so the window, its taskbar
# button and a pinned shortcut are one app (not "Python").
Add-Type -Language CSharp @"
using System;
using System.Runtime.InteropServices;
using System.Runtime.InteropServices.ComTypes;
using System.Text;

namespace JarvisApp {
  [ComImport, Guid("000214F9-0000-0000-C000-000000000046"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  interface IShellLinkW {
    void GetPath([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder f, int cch, IntPtr fd, uint flags);
    void GetIDList(out IntPtr pidl);
    void SetIDList(IntPtr pidl);
    void GetDescription([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder s, int cch);
    void SetDescription([MarshalAs(UnmanagedType.LPWStr)] string s);
    void GetWorkingDirectory([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder s, int cch);
    void SetWorkingDirectory([MarshalAs(UnmanagedType.LPWStr)] string s);
    void GetArguments([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder s, int cch);
    void SetArguments([MarshalAs(UnmanagedType.LPWStr)] string s);
    void GetHotkey(out short k);
    void SetHotkey(short k);
    void GetShowCmd(out int c);
    void SetShowCmd(int c);
    void GetIconLocation([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder s, int cch, out int i);
    void SetIconLocation([MarshalAs(UnmanagedType.LPWStr)] string s, int i);
    void SetRelativePath([MarshalAs(UnmanagedType.LPWStr)] string s, uint r);
    void Resolve(IntPtr hwnd, uint flags);
    void SetPath([MarshalAs(UnmanagedType.LPWStr)] string s);
  }

  [ComImport, Guid("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  interface IPropertyStore {
    void GetCount(out uint n);
    void GetAt(uint i, out PropertyKey k);
    void GetValue(ref PropertyKey k, out PropVariant v);
    void SetValue(ref PropertyKey k, ref PropVariant v);
    void Commit();
  }

  [StructLayout(LayoutKind.Sequential, Pack = 4)]
  public struct PropertyKey { public Guid fmtid; public uint pid; }

  [StructLayout(LayoutKind.Explicit)]
  public struct PropVariant {
    [FieldOffset(0)] public ushort vt;
    [FieldOffset(8)] public IntPtr p;
    [FieldOffset(16)] public IntPtr pad;
  }

  public static class Shortcut {
    public static void Create(string lnk, string target, string args, string dir, string icon, string desc, string appId) {
      var link = (IShellLinkW)Activator.CreateInstance(Type.GetTypeFromCLSID(new Guid("00021401-0000-0000-C000-000000000046")));
      link.SetPath(target);
      link.SetArguments(args);
      link.SetWorkingDirectory(dir);
      link.SetIconLocation(icon, 0);
      link.SetDescription(desc);
      if (!string.IsNullOrEmpty(appId)) {
        var store = (IPropertyStore)link;
        var key = new PropertyKey { fmtid = new Guid("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3"), pid = 5 };
        var v = new PropVariant { vt = 31, p = Marshal.StringToCoTaskMemUni(appId) };   // VT_LPWSTR
        try { store.SetValue(ref key, ref v); store.Commit(); } finally { Marshal.FreeCoTaskMem(v.p); }
      }
      ((IPersistFile)link).Save(lnk, true);
    }
  }
}
"@

[JarvisApp.Shortcut]::Create($Link, $Python, "`"$(Join-Path $Repo 'app\jarvis_app.py')`"", $Repo,
    (Join-Path $Repo "app\static\icons\jarvis.ico"), "Chat with Jarvis and Elmer, and run every tool as a form", "Jarvis.App")
Write-Host "Shortcut ready: Start menu > Jarvis."
