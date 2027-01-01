// Standalone developer fixture. No automation interface or application-side receiver.
using System;
using System.Reflection;
using System.Windows;
using System.Windows.Controls;
[assembly: AssemblyTitle("Viewport Reading Test")]
[assembly: AssemblyProduct("Viewport Reading Test")]
[assembly: AssemblyVersion("1.0.0.0")]

class ReadingTest {
    [STAThread] public static void Main(string[] args) {
        var app = new Application();
        var window = new Window { Title="Example notes", Width=500, Height=420,
            Left=100, Top=100, ShowActivated=false, WindowStartupLocation=WindowStartupLocation.Manual };
        var panel = new StackPanel();
        AddList(panel);
        if (args.Length==1 && args[0]=="duplicate") AddList(panel);
        if (args.Length==1 && args[0]=="password") panel.Children.Add(new PasswordBox());
        window.Content=panel;
        app.Run(window);
    }
    static void AddList(StackPanel panel) {
        var list=new ListBox { Name="ReadingList", Height=160, Width=400 };
        for (int n=0;n<60;n++) list.Items.Add("Line "+n);
        panel.Children.Add(list);
    }
}
