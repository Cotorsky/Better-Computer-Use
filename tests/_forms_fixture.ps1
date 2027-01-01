# Fixed synthetic controls only. No user input and no target window parameters.
$ErrorActionPreference = 'Stop'
Add-Type -ReferencedAssemblies System.Windows.Forms,System.Drawing -TypeDefinition @'
using System;
using System.Threading;
using System.Drawing;
using System.Windows.Forms;
using System.Runtime.InteropServices;

public sealed class SampleForm : Form {
    [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] static extern IntPtr GetKeyboardLayout(uint thread);
    static volatile bool end;
    protected override bool ShowWithoutActivation { get { return true; } }
    protected override CreateParams CreateParams {
        get { var p=base.CreateParams; p.ExStyle |= 0x08000080; return p; }
    }
    public static void Sample() {
        using (var form = new SampleForm()) {
            form.ShowInTaskbar=false;
            form.StartPosition=FormStartPosition.Manual;
            form.Bounds=new Rectangle(SystemInformation.VirtualScreen.Left-2000,0,550,385);
            var ed=new TextBox { Bounds=new Rectangle(5,5,245,110), Multiline=true,
                Text="Original", ScrollBars=ScrollBars.Vertical };
            var list=new ListBox { Bounds=new Rectangle(265,5,245,225) };
            var password=new TextBox { Bounds=new Rectangle(5,130,200,30), PasswordChar='*' };
            var ro=new TextBox { Bounds=new Rectangle(5,165,200,30), ReadOnly=true };
            var selected=new TextBox { Bounds=new Rectangle(5,200,200,30), Text="Selected" };
            for(int i=0;i<100;i++){list.Items.Add("Item "+i);}
            form.Controls.AddRange(new Control[]{ed,list,password,ro,selected});
            var layout=GetKeyboardLayout(0);
            int activations=0;
            form.Activated += delegate {activations++;};
            form.Show();
            Application.DoEvents();
            ed.SelectionStart=ed.TextLength;
            ed.SelectionLength=0;
            selected.Select(1,3);
            if(form.Right>=SystemInformation.VirtualScreen.Left||GetForegroundWindow()==form.Handle)
                throw new Exception("Expected off-screen background fixture");
            Console.WriteLine("[{0},{1},{2},{3},{4},{5}]",form.Handle,ed.Handle,list.Handle,password.Handle,ro.Handle,selected.Handle);
            Console.Out.Flush();
            var waiter=new Thread(delegate(){Console.ReadLine();end=true;});
            waiter.IsBackground=true;
            waiter.Start();
            var deadline=DateTime.UtcNow.AddSeconds(30);
            int foreground=0;
            while(!end && DateTime.UtcNow<deadline){
                if(GetForegroundWindow()==form.Handle)foreground++;
                Application.DoEvents();
                Thread.Sleep(4);
            }
            var correct=ed.Text=="Original\u4e2d\u6587\ud83c\udf1f";
            Console.WriteLine("[{0},{1},{2},{3},{4},{5},{6}]",correct?1:0,list.SelectedIndex,list.TopIndex,
                activations,foreground,layout==GetKeyboardLayout(0)?1:0,
                selected.Text=="Selected"&&password.Text==""&&ro.Text==""?1:0);
        }
    }
}
'@
[SampleForm]::Sample()
