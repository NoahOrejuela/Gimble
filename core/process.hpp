// A child process with pipes, on any desktop system.
#pragma once
#include <cstdio>
#include <stdexcept>
#include <string>
#include <vector>

#include "vendor/subprocess.h"

namespace gimble {

class Process {
public:
    Process(const std::vector<std::string>& command, bool show_errors) {
        std::vector<const char*> argv;
        for (const auto& c : command) argv.push_back(c.c_str());
        argv.push_back(nullptr);
        int options = subprocess_option_inherit_environment | subprocess_option_search_user_path | subprocess_option_no_window;
        if (show_errors) options |= subprocess_option_combined_stdout_stderr;
        if (subprocess_create(argv.data(), options, &child_)) throw std::runtime_error("cannot start " + command[0]);
        open_ = true;
    }
    Process(const Process&) = delete;
    Process& operator=(const Process&) = delete;
    ~Process() { if (open_) { subprocess_terminate(&child_); subprocess_destroy(&child_); } }

    void send(const std::string& text) {
        FILE* in = subprocess_stdin(&child_);
        if (!in || fwrite(text.data(), 1, text.size(), in) != text.size() || fflush(in))
            throw std::runtime_error("a helper program stopped listening");
    }
    // One line without its end, or throws when the child is gone.
    std::string line() {
        std::string out;
        for (int c; (c = fgetc(subprocess_stdout(&child_))) != EOF;) {
            if (c == '\n') return out;
            out += static_cast<char>(c);
        }
        throw std::runtime_error("a helper program stopped" + (out.empty() ? "" : ": " + out));
    }
    // Closes its input, and returns all it prints and its exit code.
    std::pair<std::string, int> finish() {
        std::string out;
        if (child_.stdin_file) { fclose(child_.stdin_file); child_.stdin_file = nullptr; }
        char buffer[4096];
        for (size_t n; (n = fread(buffer, 1, sizeof buffer, subprocess_stdout(&child_))) > 0;) out.append(buffer, n);
        int code = 1;
        subprocess_join(&child_, &code);
        subprocess_destroy(&child_);
        open_ = false;
        return {out, code};
    }

private:
    subprocess_s child_{};
    bool open_ = false;
};

}  // namespace gimble
