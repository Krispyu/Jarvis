// Установщик Jarvis. Всё нужное уже внутри: интернет, Python и права администратора не требуются.
// Собирается дважды: с архивом программы это установщик, с /define:UNINSTALL маленький Uninstall.exe.
using System;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Runtime.InteropServices.ComTypes;
using System.Text;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using Microsoft.Win32;

[assembly: AssemblyTitle("Установка Jarvis")]
[assembly: AssemblyProduct("Jarvis")]

[ComImport, Guid("00021401-0000-0000-C000-000000000046")]
class ShellLink { }

[ComImport, Guid("000214F9-0000-0000-C000-000000000046"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IShellLinkW
{
    void GetPath([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder file, int size, IntPtr data, uint flags);
    void _2(); void _3(); void _4(); void _5(); void _6();
    void SetWorkingDirectory([MarshalAs(UnmanagedType.LPWStr)] string dir);
    void _8(); void _9(); void _10(); void _11(); void _12(); void _13(); void _14(); void _15(); void _16(); void _17();
    void SetPath([MarshalAs(UnmanagedType.LPWStr)] string file);
}

static class Setup
{
#if TEST
    const string Id = "JarvisTest", Title = "Jarvis тест";
#else
    const string Id = "Jarvis", Title = "Jarvis";
#endif
    static readonly string Dir = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Programs", Id);
    static readonly string Exe = Path.Combine(Dir, "Jarvis.exe"), App = Path.Combine(Dir, "app"), UninstallExe = Path.Combine(Dir, "Uninstall.exe");
    const string UninstallKey = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\" + Id;

    static string[] Shortcuts
    {
        get
        {
            return new[] { Environment.SpecialFolder.Programs, Environment.SpecialFolder.DesktopDirectory }
                .Select(f => Path.Combine(Environment.GetFolderPath(f), Title + ".lnk")).ToArray();
        }
    }

    [STAThread]
    static int Main(string[] args)
    {
        bool quiet = args.Contains("--quiet");
        try
        {
#if UNINSTALL
            if (!quiet && MessageBox.Show("Удалить Jarvis? Твои настройки останутся в папке JarvisVoiceInput.", "Jarvis", MessageBoxButton.YesNo) != MessageBoxResult.Yes) return 0;
            Uninstall();
#else
            if (quiet) Install(delegate { }); else ShowWindow();
#endif
            return 0;
        }
        catch (Exception e)
        {
            if (quiet) Console.Error.WriteLine(e); else MessageBox.Show("Не получилось: " + e.Message, "Jarvis");
            return 1;
        }
    }

    // Закрываем только установленную копию, чужие процессы не трогаем.
    static void CloseApp()
    {
        foreach (Process p in Process.GetProcessesByName("pythonw").Concat(Process.GetProcessesByName("Jarvis")))
        {
            string path;
            try { path = p.MainModule.FileName; }
            catch (InvalidOperationException) { continue; }
            catch (System.ComponentModel.Win32Exception) { continue; }
            if (path.StartsWith(Dir + "\\", StringComparison.OrdinalIgnoreCase)) { p.Kill(); p.WaitForExit(5000); }
        }
    }

    [DllImport("shell32.dll")] static extern void SHChangeNotify(int what, uint flags, IntPtr a, IntPtr b);

    static void Install(Action<double> report)
    {
        CloseApp();
        // Старую версию убираем целиком, чтобы её файлы не смешались с новыми. Настройки лежат в другой папке.
        if (Directory.Exists(App)) Directory.Delete(App, true);
        Directory.CreateDirectory(Dir);
        long size = 0;
        using (Stream s = Assembly.GetExecutingAssembly().GetManifestResourceStream("payload.zip"))
        using (var zip = new ZipArchive(s))
        {
            long total = zip.Entries.Sum(e => e.Length);
            foreach (ZipArchiveEntry e in zip.Entries)
            {
                string target = Path.Combine(Dir, e.FullName.Replace('/', '\\'));
                Directory.CreateDirectory(Path.GetDirectoryName(target));
                if (e.Name != "") e.ExtractToFile(target, true);
                size += e.Length;
                report((double)size / total);
            }
        }
        foreach (string path in Shortcuts)
        {
            // Не WScript.Shell: он не умеет русские имена, если язык системы не русский.
            var link = (IShellLinkW)new ShellLink();
            link.SetPath(Exe);
            link.SetWorkingDirectory(Dir);
            ((IPersistFile)link).Save(path, true);
        }
        using (RegistryKey k = Registry.CurrentUser.CreateSubKey(UninstallKey))
        {
            k.SetValue("DisplayName", Title);
            k.SetValue("DisplayIcon", Exe);
            k.SetValue("DisplayVersion", Assembly.GetExecutingAssembly().GetName().Version.ToString(2));
            k.SetValue("InstallLocation", Dir);
            k.SetValue("UninstallString", "\"" + UninstallExe + "\"");
            k.SetValue("EstimatedSize", (int)(size / 1024), RegistryValueKind.DWord);
            k.SetValue("NoModify", 1, RegistryValueKind.DWord);
            k.SetValue("NoRepair", 1, RegistryValueKind.DWord);
        }
        SHChangeNotify(0x8000000, 0, IntPtr.Zero, IntPtr.Zero);
    }

    static void Uninstall()
    {
        CloseApp();
        foreach (string s in Shortcuts) File.Delete(s);
        // Ярлык автозапуска создаёт сама программа. Убираем его, только если он ведёт на эту копию.
        string startup = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Startup), "Jarvis.lnk");
        if (File.Exists(startup))
        {
            var link = (IShellLinkW)new ShellLink();
            ((IPersistFile)link).Load(startup, 0);
            var target = new StringBuilder(1024);
            link.GetPath(target, target.Capacity, IntPtr.Zero, 0);
            Marshal.FinalReleaseComObject(link);
            if (target.ToString().Equals(Exe, StringComparison.OrdinalIgnoreCase)) File.Delete(startup);
        }
        if (Directory.Exists(App)) Directory.Delete(App, true);
        foreach (string f in new[] { Exe, Path.Combine(Dir, "START.txt") }) File.Delete(f);
        Registry.CurrentUser.DeleteSubKeyTree(UninstallKey, false);
        // Сам себя запущенный файл удалить не может, это доделает cmd. rmdir без /s не тронет непустую папку.
        Process.Start(new ProcessStartInfo("cmd.exe", "/c ping -n 3 127.0.0.1 >nul & del \"" + UninstallExe + "\" & rmdir \"" + Dir + "\"")
        { CreateNoWindow = true, UseShellExecute = false, WorkingDirectory = Path.GetTempPath() });
    }

    static Brush Color(string c) { return new SolidColorBrush((Color)ColorConverter.ConvertFromString(c)); }

    static void ShowWindow()
    {
        var text = new TextBlock { Text = "Зажми клавишу, скажи фразу, и Jarvis напечатает её за тебя. Всё работает на твоём компьютере, без интернета.", TextWrapping = TextWrapping.Wrap, Foreground = Color("#B0A5D3"), Margin = new Thickness(0, 6, 0, 20), MinHeight = 62 };
        var fill = new Border { Background = Color("#FF4D6D"), CornerRadius = new CornerRadius(3), HorizontalAlignment = HorizontalAlignment.Left, Width = 0 };
        var bar = new Border { Background = Color("#33285F"), CornerRadius = new CornerRadius(3), Height = 6, Child = fill, Margin = new Thickness(0, 0, 0, 20), Visibility = Visibility.Hidden };
        var label = new FrameworkElementFactory(typeof(ContentPresenter));
        label.SetValue(FrameworkElement.HorizontalAlignmentProperty, HorizontalAlignment.Center);
        label.SetValue(FrameworkElement.VerticalAlignmentProperty, VerticalAlignment.Center);
        var face = new FrameworkElementFactory(typeof(Border));
        face.SetValue(Border.BackgroundProperty, Color("#FFD9A0"));
        face.SetValue(Border.CornerRadiusProperty, new CornerRadius(8));
        face.AppendChild(label);
        var button = new Button { Content = "Установить", Height = 50, FontSize = 18, FontWeight = FontWeights.SemiBold, Foreground = Color("#17122E"), Cursor = System.Windows.Input.Cursors.Hand, IsDefault = true, Template = new ControlTemplate(typeof(Button)) { VisualTree = face } };
        var stack = new StackPanel { Margin = new Thickness(28, 22, 28, 28) };
        stack.Children.Add(new TextBlock { Text = "Jarvis", FontSize = 38, FontWeight = FontWeights.Bold, Foreground = Color("#F5EFFF") });
        stack.Children.Add(text);
        stack.Children.Add(bar);
        stack.Children.Add(button);
        var win = new Window { Title = "Установка Jarvis", Width = 430, SizeToContent = SizeToContent.Height, ResizeMode = ResizeMode.CanMinimize, WindowStartupLocation = WindowStartupLocation.CenterScreen, Background = Color("#221A42"), FontFamily = new FontFamily("Segoe UI"), FontSize = 15, Content = stack };

        bool done = false;
        button.Click += async delegate
        {
            if (done) { Process.Start(Exe); win.Close(); return; }
            button.IsEnabled = false;
            button.Opacity = 0.45;
            button.Content = "Устанавливаю";
            bar.Visibility = Visibility.Visible;
            try
            {
                await Task.Run(() => Install(p => win.Dispatcher.BeginInvoke((Action)(() => fill.Width = bar.ActualWidth * p))));
                done = true;
                text.Text = "Готово. Ярлык лежит на рабочем столе и в меню «Пуск». После запуска ищи летучую мышь возле часов.";
                button.Content = "Запустить";
            }
            catch (Exception e)
            {
                text.Text = "Не получилось: " + e.Message;
                button.Content = "Попробовать ещё раз";
            }
            button.IsEnabled = true;
            button.Opacity = 1;
        };
        new Application().Run(win);
    }
}
