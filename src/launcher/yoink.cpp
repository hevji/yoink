// yoink - native launcher for yoink.py
//
// Runs the Python entry point that sits next to this executable, forwards all
// command-line arguments, and returns Python's exit code.
// Build on Windows with: .\build.ps1
// Build on Linux/macOS with: ./build.sh

#ifdef _WIN32

#define UNICODE
#define _UNICODE

#include <windows.h>
#include <shellapi.h>

#include <cstdio>
#include <string>
#include <vector>

#ifdef _MSC_VER
#pragma comment(lib, "shell32.lib")
#endif

namespace {

struct PythonCommand {
    std::wstring executable;
    std::vector<std::wstring> prefix;
};

bool file_exists(const std::wstring& path) {
    const DWORD attributes = GetFileAttributesW(path.c_str());
    return attributes != INVALID_FILE_ATTRIBUTES &&
           (attributes & FILE_ATTRIBUTE_DIRECTORY) == 0;
}

std::wstring environment_value(const wchar_t* name) {
    const DWORD needed = GetEnvironmentVariableW(name, nullptr, 0);
    if (needed == 0) {
        return {};
    }

    std::wstring value(needed, L'\0');
    const DWORD written = GetEnvironmentVariableW(name, value.data(), needed);
    if (written == 0 || written >= needed) {
        return {};
    }
    value.resize(written);
    return value;
}

std::wstring join_path(const std::wstring& directory, const std::wstring& name) {
    if (directory.empty()) {
        return name;
    }
    const wchar_t last = directory.back();
    if (last == L'\\' || last == L'/') {
        return directory + name;
    }
    return directory + L"\\" + name;
}

std::wstring expand_environment(const std::wstring& value) {
    const DWORD needed = ExpandEnvironmentStringsW(value.c_str(), nullptr, 0);
    if (needed == 0) {
        return value;
    }

    std::wstring expanded(needed, L'\0');
    const DWORD written =
        ExpandEnvironmentStringsW(value.c_str(), expanded.data(), needed);
    if (written == 0 || written > needed) {
        return value;
    }
    expanded.resize(written - 1);
    return expanded;
}

std::wstring search_path(const std::wstring& executable_name) {
    const std::wstring path = environment_value(L"PATH");
    size_t start = 0;

    while (start <= path.size()) {
        const size_t end = path.find(L';', start);
        const size_t length =
            end == std::wstring::npos ? std::wstring::npos : end - start;
        std::wstring directory = path.substr(start, length);

        if (directory.size() >= 2 && directory.front() == L'"' &&
            directory.back() == L'"') {
            directory = directory.substr(1, directory.size() - 2);
        }
        directory = expand_environment(directory);

        if (!directory.empty()) {
            const std::wstring candidate = join_path(directory, executable_name);
            if (file_exists(candidate)) {
                return candidate;
            }
        }

        if (end == std::wstring::npos) {
            break;
        }
        start = end + 1;
    }
    return {};
}

std::wstring module_path() {
    std::vector<wchar_t> buffer(MAX_PATH);

    for (;;) {
        const DWORD length =
            GetModuleFileNameW(nullptr, buffer.data(), static_cast<DWORD>(buffer.size()));
        if (length == 0) {
            return {};
        }
        if (length < buffer.size()) {
            return std::wstring(buffer.data(), length);
        }
        buffer.resize(buffer.size() * 2);
    }
}

// Quote one argument using the rules used by CommandLineToArgvW.
std::wstring quote_argument(const std::wstring& argument) {
    if (argument.empty()) {
        return L"\"\"";
    }
    if (argument.find_first_of(L" \t\n\v\"") == std::wstring::npos) {
        return argument;
    }

    std::wstring quoted = L"\"";
    size_t backslashes = 0;

    for (const wchar_t character : argument) {
        if (character == L'\\') {
            ++backslashes;
            continue;
        }
        if (character == L'"') {
            quoted.append(backslashes * 2 + 1, L'\\');
            quoted.push_back(L'"');
        } else {
            quoted.append(backslashes, L'\\');
            quoted.push_back(character);
        }
        backslashes = 0;
    }

    quoted.append(backslashes * 2, L'\\');
    quoted.push_back(L'"');
    return quoted;
}

bool is_windows_apps_alias(const std::wstring& path) {
    return path.find(L"\\WindowsApps\\") != std::wstring::npos;
}

PythonCommand find_python() {
    const std::wstring override = environment_value(L"YOINK_PYTHON");
    if (!override.empty()) {
        if (file_exists(override)) {
            return {override, {}};
        }
        std::wstring found = search_path(override);
        if (found.empty() && override.find(L'.') == std::wstring::npos) {
            found = search_path(override + L".exe");
        }
        return {found.empty() ? override : found, {}};
    }

    for (const wchar_t* name : {L"python.exe", L"python3.exe"}) {
        const std::wstring found = search_path(name);
        if (!found.empty() && !is_windows_apps_alias(found)) {
            return {found, {}};
        }
    }

    const std::wstring launcher = search_path(L"py.exe");
    if (!launcher.empty()) {
        return {launcher, {L"-3"}};
    }

    return {};
}

void print_windows_error(const wchar_t* context, DWORD code) {
    LPWSTR message = nullptr;
    FormatMessageW(
        FORMAT_MESSAGE_ALLOCATE_BUFFER | FORMAT_MESSAGE_FROM_SYSTEM |
            FORMAT_MESSAGE_IGNORE_INSERTS,
        nullptr, code, 0, reinterpret_cast<LPWSTR>(&message), 0, nullptr);

    std::fwprintf(stderr, L"yoink: %ls (error %lu)\n", context, code);
    if (message != nullptr) {
        std::fwprintf(stderr, L"  %ls", message);
        LocalFree(message);
    }
}

BOOL WINAPI ignore_console_interrupt(DWORD event_type) {
    // Let the Python child handle Ctrl+C and Ctrl+Break; the launcher only
    // needs to wait for it and return its exit code.
    return (event_type == CTRL_C_EVENT || event_type == CTRL_BREAK_EVENT) ? TRUE
                                                                         : FALSE;
}

}  // namespace

int main() {
    int argument_count = 0;
    LPWSTR* arguments = CommandLineToArgvW(GetCommandLineW(), &argument_count);
    if (arguments == nullptr) {
        std::fwprintf(stderr, L"yoink: could not read command-line arguments\n");
        return 1;
    }

    const std::wstring launcher_path = module_path();
    const size_t separator = launcher_path.find_last_of(L"\\/");
    const std::wstring launcher_directory =
        separator == std::wstring::npos ? std::wstring(L".")
                                        : launcher_path.substr(0, separator);

    std::wstring script = environment_value(L"YOINK_SCRIPT");
    if (script.empty()) {
        script = join_path(launcher_directory, L"yoink.py");
        if (!file_exists(script)) {
            // build.ps1 puts the launcher in bin\, one level below yoink.py.
            const std::wstring candidate =
                join_path(join_path(launcher_directory, L".."), L"yoink.py");
            if (file_exists(candidate)) {
                script = candidate;
            }
        }
    }

    if (!file_exists(script)) {
        std::fwprintf(stderr, L"yoink: cannot find %ls\n", script.c_str());
        std::fwprintf(stderr,
                      L"  Keep yoink.py next to yoink.exe or one level above it, "
                      L"or set YOINK_SCRIPT.\n");
        LocalFree(arguments);
        return 1;
    }

    const PythonCommand python = find_python();
    if (python.executable.empty()) {
        std::fwprintf(stderr, L"yoink: Python was not found on PATH.\n");
        std::fwprintf(stderr,
                      L"  Install Python or set YOINK_PYTHON to python.exe.\n");
        std::fwprintf(stderr,
                      L"  https://www.python.org/downloads/windows/\n");
        LocalFree(arguments);
        return 1;
    }

    std::wstring command_line = quote_argument(python.executable);
    for (const std::wstring& prefix : python.prefix) {
        command_line += L" " + quote_argument(prefix);
    }
    command_line += L" " + quote_argument(script);
    for (int index = 1; index < argument_count; ++index) {
        command_line += L" " + quote_argument(arguments[index]);
    }
    LocalFree(arguments);

    SetConsoleCtrlHandler(ignore_console_interrupt, TRUE);

    std::vector<wchar_t> mutable_command(command_line.begin(), command_line.end());
    mutable_command.push_back(L'\0');

    STARTUPINFOW startup_info{};
    startup_info.cb = sizeof(startup_info);
    PROCESS_INFORMATION process_info{};

    if (!CreateProcessW(python.executable.c_str(), mutable_command.data(), nullptr,
                        nullptr, TRUE, 0, nullptr, nullptr, &startup_info,
                        &process_info)) {
        const DWORD error = GetLastError();
        std::fwprintf(stderr, L"yoink: could not start %ls\n",
                      python.executable.c_str());
        print_windows_error(L"CreateProcess failed", error);
        return 1;
    }

    WaitForSingleObject(process_info.hProcess, INFINITE);

    DWORD exit_code = 1;
    GetExitCodeProcess(process_info.hProcess, &exit_code);

    CloseHandle(process_info.hThread);
    CloseHandle(process_info.hProcess);
    return static_cast<int>(exit_code);
}

#else  // POSIX (Linux, macOS, BSD)

#include <cerrno>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>

#include <limits.h>
#include <sys/stat.h>
#include <unistd.h>

#ifdef __APPLE__
#include <mach-o/dyld.h>
#endif

namespace {

bool file_exists(const std::string& path) {
    struct stat info {};
    return ::stat(path.c_str(), &info) == 0 && S_ISREG(info.st_mode);
}

bool is_executable(const std::string& path) {
    return ::access(path.c_str(), X_OK) == 0 && file_exists(path);
}

std::string environment_value(const char* name) {
    const char* value = std::getenv(name);
    return value == nullptr ? std::string() : std::string(value);
}

std::string join_path(const std::string& directory, const std::string& name) {
    if (directory.empty()) {
        return name;
    }
    if (directory.back() == '/') {
        return directory + name;
    }
    return directory + "/" + name;
}

std::string directory_name(const std::string& path) {
    const size_t separator = path.find_last_of('/');
    if (separator == std::string::npos) {
        return ".";
    }
    if (separator == 0) {
        return "/";
    }
    return path.substr(0, separator);
}

std::string search_path(const std::string& executable_name) {
    const std::string path = environment_value("PATH");
    size_t start = 0;

    while (start <= path.size()) {
        const size_t end = path.find(':', start);
        const size_t length =
            end == std::string::npos ? std::string::npos : end - start;
        const std::string directory = path.substr(start, length);

        if (!directory.empty()) {
            const std::string candidate = join_path(directory, executable_name);
            if (is_executable(candidate)) {
                return candidate;
            }
        }

        if (end == std::string::npos) {
            break;
        }
        start = end + 1;
    }
    return {};
}

std::string module_path(const char* argv0) {
#if defined(__APPLE__)
    uint32_t size = 0;
    _NSGetExecutablePath(nullptr, &size);
    std::vector<char> buffer(size + 1, '\0');
    if (_NSGetExecutablePath(buffer.data(), &size) != 0) {
        return {};
    }
    char resolved[PATH_MAX];
    if (::realpath(buffer.data(), resolved) != nullptr) {
        return resolved;
    }
    return buffer.data();
#elif defined(__linux__)
    std::vector<char> buffer(256);
    for (;;) {
        const ssize_t length =
            ::readlink("/proc/self/exe", buffer.data(), buffer.size() - 1);
        if (length < 0) {
            return {};
        }
        if (static_cast<size_t>(length) < buffer.size() - 1) {
            buffer[static_cast<size_t>(length)] = '\0';
            return buffer.data();
        }
        buffer.resize(buffer.size() * 2);
    }
#else
    char resolved[PATH_MAX];
    if (::realpath(argv0, resolved) != nullptr) {
        return resolved;
    }
    return argv0;
#endif
}

std::string find_python() {
    const std::string override = environment_value("YOINK_PYTHON");
    if (!override.empty()) {
        if (override.find('/') != std::string::npos) {
            return override;
        }
        const std::string found = search_path(override);
        return found.empty() ? override : found;
    }

    for (const char* name : {"python3", "python"}) {
        const std::string found = search_path(name);
        if (!found.empty()) {
            return found;
        }
    }
    return {};
}

}  // namespace

int main(int argc, char** argv) {
    const std::string launcher_path = module_path(argv[0]);
    const std::string launcher_directory =
        launcher_path.empty() ? std::string(".") : directory_name(launcher_path);

    std::string script = environment_value("YOINK_SCRIPT");
    if (script.empty()) {
        script = join_path(launcher_directory, "yoink.py");
        if (!file_exists(script)) {
            // build.sh puts the launcher in bin/, one level below yoink.py.
            const std::string candidate =
                join_path(join_path(launcher_directory, ".."), "yoink.py");
            if (file_exists(candidate)) {
                script = candidate;
            }
        }
    }

    if (!file_exists(script)) {
        std::fprintf(stderr, "yoink: cannot find %s\n", script.c_str());
        std::fprintf(stderr,
                     "  Keep yoink.py next to the launcher, or set YOINK_SCRIPT.\n");
        return 1;
    }

    const std::string python = find_python();
    if (python.empty()) {
        std::fprintf(stderr, "yoink: Python 3 was not found on PATH.\n");
        std::fprintf(stderr,
                     "  Install Python or set YOINK_PYTHON to the python3 executable.\n");
        std::fprintf(stderr, "  https://www.python.org/downloads/\n");
        return 1;
    }

    std::vector<std::string> storage;
    storage.reserve(static_cast<size_t>(argc) + 1);
    storage.push_back(python);
    storage.push_back(script);
    for (int index = 1; index < argc; ++index) {
        storage.emplace_back(argv[index]);
    }

    std::vector<char*> arguments;
    arguments.reserve(storage.size() + 1);
    for (std::string& value : storage) {
        arguments.push_back(value.data());
    }
    arguments.push_back(nullptr);

    // exec replaces this process, so Python keeps the terminal, signals and
    // exit code without any forwarding.
    ::execvp(python.c_str(), arguments.data());

    std::fprintf(stderr, "yoink: could not start %s: %s\n", python.c_str(),
                 std::strerror(errno));
    return 1;
}

#endif
