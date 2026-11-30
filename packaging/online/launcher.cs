// SPDX-License-Identifier: GPL-3.0-only
using System;
using System.Diagnostics;
using System.IO;
using System.Windows.Forms;
using System.Drawing;
using System.Threading.Tasks;
using System.Runtime.InteropServices;

static class Launcher {
    [DllImport("shell32.dll", CharSet=CharSet.Unicode)]
    static extern int SetCurrentProcessExplicitAppUserModelID(string id);
    static readonly object logLock = new object();
    static string root = AppDomain.CurrentDomain.BaseDirectory;
    static string script = Path.Combine(root, "packaging", "online", "bootstrap.py");
    static int Run(string version, string args, Action<string> output) {
        var info = new ProcessStartInfo("py.exe", version+" "+args);
        info.UseShellExecute=false; info.CreateNoWindow=true;
        info.RedirectStandardOutput=true; info.RedirectStandardError=true;
        info.WorkingDirectory=root;
        using(var p=new Process()) {
            p.StartInfo=info;
            p.OutputDataReceived+=(s,e)=>{if(e.Data!=null)output(e.Data);};
            p.ErrorDataReceived+=(s,e)=>{if(e.Data!=null)output(e.Data);};
            p.Start(); p.BeginOutputReadLine(); p.BeginErrorReadLine(); p.WaitForExit();
            return p.ExitCode;
        }
    }
    [STAThread]
    static int Main(string[] args) {
        SetCurrentProcessExplicitAppUserModelID("CamWall.Desktop");
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        bool smoke=Array.IndexOf(args,"--offline-smoke")>=0;
        int exit=1;
        using(var form=new Form()) {
            form.Text="CamWall"; form.ClientSize=new Size(460,160);
            form.StartPosition=FormStartPosition.CenterScreen;
            form.FormBorderStyle=FormBorderStyle.FixedDialog;
            form.MaximizeBox=false; form.MinimizeBox=false; form.ControlBox=false;
            form.Icon=Icon.ExtractAssociatedIcon(Application.ExecutablePath);
            var title=new Label {Text="Preparing CamWall",Font=new Font("Segoe UI",16,FontStyle.Bold),AutoSize=true,Location=new Point(20,20)};
            var status=new Label {Text="Checking Python and application dependencies...",Location=new Point(22,62),Size=new Size(416,42),AutoEllipsis=true};
            var bar=new ProgressBar {Location=new Point(22,115),Size=new Size(416,16),Style=ProgressBarStyle.Marquee};
            form.Controls.AddRange(new Control[]{title,status,bar});
            form.Shown+=async(s,e)=>{
                string log=Path.Combine(Path.GetTempPath(),"CamWall-launcher-"+Guid.NewGuid().ToString("N")+".log");
                try {
                    await Task.Run(()=>{
                        Action<string> report=line=>{
                            lock(logLock) File.AppendAllText(log,line+Environment.NewLine);
                            if(!form.IsDisposed)form.BeginInvoke((Action)(()=>status.Text=line));
                        };
                        string version=null;
                        foreach(string v in new[]{"-3.12","-3.13"}) {
                            if(Run(v,"-c \"import sys\"",report)==0){version=v;break;}
                        }
                        if(version==null)throw new Exception("Install Python 3.12 or 3.13 with the Python Launcher (py.exe), then reopen CamWall.");
                        exit=Run(version,"\""+script+"\" --prepare",report);
                        if(exit!=0)throw new Exception("Dependency installation failed. Log: "+log);
                        if(smoke){exit=Run(version,"\""+script+"\" --offline-smoke",report);}
                        else {
                            var p=new ProcessStartInfo("pyw.exe",version+" \""+script+"\" --launch");
                            p.WorkingDirectory=root;p.UseShellExecute=false;p.CreateNoWindow=true;
                            Process.Start(p);
                        }
                    });
                } catch(Exception ex) {
                    exit=1;
                    if(!smoke)MessageBox.Show(form,ex.Message,"CamWall could not start",MessageBoxButtons.OK,MessageBoxIcon.Error);
                    else File.AppendAllText(log,ex.ToString());
                } finally {form.Close();}
            };
            Application.Run(form);
        }
        return exit;
    }
}
