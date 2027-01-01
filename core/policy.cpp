#include "policy.hpp"

#include <algorithm>
#include <cctype>
#include <set>

namespace fs = std::filesystem;
using nlohmann::json;

namespace gimble {

std::vector<std::string> words(const std::string& text) {
    std::vector<std::string> out;
    std::string word;
    for (unsigned char c : text + " ") {
        if (std::isalnum(c)) word += static_cast<char>(std::tolower(c));
        else if (!word.empty()) { out.push_back(word); word.clear(); }
    }
    return out;
}

// Words in a harness command that mean it may destroy, publish, pay, or act on other machines.
static const std::set<std::string> COSTLY = {
    "delete", "rm", "remove", "destroy", "drop", "purge", "wipe", "erase", "format", "reset", "overwrite", "force",
    "replace", "publish", "upload", "push", "send", "post", "deploy", "pay", "buy", "approve", "release", "isolate",
    "block", "disable", "kill", "quarantine", "high", "unattended", "watch", "yes", "sudo", "shutdown"};

static bool inside(const std::string& path, const fs::path& job, bool itself) {
    std::error_code bad;
    fs::path p(path);
    if (path.empty() || path[0] == '~') return false;
    // weakly_canonical follows links, so a link out of the folder counts as outside.
    fs::path full = fs::weakly_canonical(p.is_absolute() ? p : job / p, bad), root = fs::weakly_canonical(job, bad);
    if (bad) return false;
    auto end = std::mismatch(root.begin(), root.end(), full.begin(), full.end()).first;
    return end == root.end() && (itself || full != root);
}

static bool in_harness(const std::string& path, const fs::path& harness) {
    if (path == "HARNESS") return true;
    return path.rfind("HARNESS/", 0) == 0 && inside(path.size() > 8 ? path.substr(8) : ".", harness, true);
}

static std::string text(const json& args, const char* key) {
    if (!args.is_object() || !args.contains(key)) return "";
    return args[key].is_string() ? args[key].get<std::string>() : args[key].dump();
}

static bool local(const std::string& url) {
    for (std::string start : {"http://127.0.0.1", "http://localhost", "http://[::1]"}) {
        if (url.rfind(start, 0) != 0) continue;
        char next = url.size() > start.size() ? url[start.size()] : '/';
        if (next == '/') return true;
        if (next != ':') return false;                       // localhost.example.com
        size_t end = url.find('/', start.size());
        std::string port = url.substr(start.size() + 1, end == std::string::npos ? end : end - start.size() - 1);
        return !port.empty() && std::all_of(port.begin(), port.end(), [](unsigned char c) { return std::isdigit(c); });
    }
    return false;                                            // also refuses user@host forms
}

Verdict judge(const std::string& tool, const json& args, const fs::path& job, const fs::path& harness) {
    if (tool == "list" || tool == "read" || tool == "search") {
        std::string path = text(args, "path");
        bool near = path.empty() || inside(path, job, true) || in_harness(path, harness);
        return {near ? Risk::look : Risk::costly, "look at something outside the job folder", path};
    }
    if (tool == "edit" || tool == "write") {
        std::string path = text(args, "path");
        return {inside(path, job, false) && !in_harness(path, harness) ? Risk::undoable : Risk::costly, "change a file outside the job folder", path};
    }
    if (tool == "request") {
        std::string url = text(args, "url");
        return {local(url) ? Risk::undoable : Risk::costly, "contact another computer", url};
    }
    if (tool == "harness") {
        // What is typed into a harness is judged like its arguments.
        std::string command = text(args, "args") + " " + text(args, "stdin");
        for (const auto& w : words(command))
            if (COSTLY.count(w)) return {Risk::costly, "run the harness with \"" + w + "\"", command};
        return {Risk::undoable, "run the harness", command};
    }
    return {Risk::costly, "use " + tool, args.dump()};
}

}  // namespace gimble
