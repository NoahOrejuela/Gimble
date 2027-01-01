#include <cstdio>
#include <filesystem>

#include "policy.hpp"
using namespace gimble;
using nlohmann::json;
namespace fs = std::filesystem;

static int bad = 0;
static void expect(Risk want, const char* tool, json args, const fs::path& job) {
    auto got = judge(tool, args, job, job / "sub");
    if (got.risk != want) { ++bad; std::printf("FAIL %s %s\n", tool, args.dump().c_str()); }
}

int main() {
    fs::path job = fs::temp_directory_path() / "gimble-policy-test";
    fs::create_directories(job / "sub");
    fs::remove(job / "way-out");
    fs::create_directory_symlink(fs::temp_directory_path(), job / "way-out");
    auto U = Risk::undoable, C = Risk::costly;
    auto L = Risk::look;
    expect(L, "read", {{"path", "a.txt"}}, job);
    expect(L, "list", {{"path", "."}}, job);
    expect(L, "list", json::object(), job);
    expect(L, "list", {{"path", "HARNESS"}}, job);
    expect(L, "read", {{"path", "HARNESS/README.md"}}, job);
    expect(C, "read", {{"path", "HARNESS/../../secret"}}, job);
    expect(C, "write", {{"path", "HARNESS/README.md"}}, job);
    expect(C, "read", {{"path", "/etc/hosts"}}, job);
    expect(C, "search", {{"path", "~/.ssh"}}, job);
    expect(C, "read", {{"path", "way-out/file"}}, job);
    expect(U, "write", {{"path", "new/deep/file.txt"}, {"content", ""}}, job);
    expect(U, "edit", {{"path", (job / "sub" / "a").string()}}, job);
    expect(C, "write", {{"path", "../elsewhere"}}, job);
    expect(C, "write", {{"path", "sub/../../elsewhere"}}, job);
    expect(C, "write", {{"path", "way-out/file"}}, job);                 // a link that leaves the folder
    expect(C, "write", {{"path", job.string() + "-2/file"}}, job);       // a neighbour with a longer name
    expect(C, "write", {{"path", "~/x"}}, job);
    expect(C, "write", json::object(), job);
    expect(U, "request", {{"url", "http://127.0.0.1:8080/x"}}, job);
    expect(C, "request", {{"url", "http://localhost.example.com/"}}, job);
    expect(C, "request", {{"url", "http://127.0.0.1:80@example.com/"}}, job);
    expect(C, "request", {{"url", "http://127.0.0.1@example.com/"}}, job);
    expect(C, "request", {{"url", "https://example.com"}}, job);
    expect(C, "request", {{"url", "file:///etc/passwd"}}, job);
    expect(U, "harness", {{"args", {"verify", "out/run"}}}, job);
    expect(U, "harness", {{"args", {"agents.toml"}}, {"stdin", "open ledgerbook"}}, job);
    expect(C, "harness", {{"args", {"run", "x", "--temperament", "high"}}}, job);
    expect(C, "harness", {{"args", {"run", "x", "--temperament=HIGH"}}}, job);
    expect(C, "harness", {{"args", "queue approve 3"}}, job);
    expect(C, "harness", {{"args", json::array()}, {"stdin", "delete my files"}}, job);
    expect(C, "no_such_tool", json::object(), job);
    fs::remove_all(job);
    std::printf(bad ? "%d wrong\n" : "policy ok\n", bad);
    return bad != 0;
}
