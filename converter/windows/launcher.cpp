// Windowed CPython host. Resolve the runtime next to Lumet.exe while keeping
// the caller's working directory for relative photo and CLI paths.
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <filesystem>
#include <vector>

int wmain(int argc, wchar_t** argv) {
    wchar_t executable[32768];
    DWORD n = GetModuleFileNameW(nullptr, executable, 32768);
    if (!n || n >= 32768) return 1;
    auto root = std::filesystem::path(executable).parent_path() / L"_internal";
    auto runtime = LoadLibraryExW((root / L"python312.dll").c_str(), nullptr,
                                  LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR | LOAD_LIBRARY_SEARCH_DEFAULT_DIRS);
    using Main = int (*)(int, wchar_t**);
    Main run = runtime ? reinterpret_cast<Main>(GetProcAddress(runtime, "Py_Main")) : nullptr;
    if (!run) {
        MessageBoxW(nullptr, L"Cannot load _internal\\python312.dll. Extract the entire Lumet ZIP first.",
                    L"Lumet", MB_OK | MB_ICONERROR);
        return 1;
    }
    std::wstring script = (root / L"startup.py").wstring();
    wchar_t noBytecode[] = L"-B", flag[] = L"-X", utf8[] = L"utf8";
    std::vector<wchar_t*> args{executable, noBytecode, flag, utf8, script.data()};
    args.insert(args.end(), argv+1, argv+argc);
    args.push_back(nullptr);
    return run(static_cast<int>(args.size()) - 1, args.data());
}
