#include "lsengine/instance.hpp"

#include <fstream>
#include <nlohmann/json.hpp>
#include <sstream>
#include <stdexcept>

namespace lse {

namespace {

template <typename T>
std::vector<T> read_vector(const nlohmann::json& j, const char* key, std::size_t size) {
    auto out = j.at(key).get<std::vector<T>>();
    if (out.size() != size) {
        throw std::runtime_error(std::string("instance field '") + key + "' has the wrong length");
    }
    return out;
}

}  // namespace

Instance parse_instance(const std::string& json_text) {
    const auto j = nlohmann::json::parse(json_text);
    Instance inst;
    inst.name = j.value("name", "");
    inst.n_weeks = j.at("weeks").get<int>();
    const auto items = j.at("items").get<std::vector<std::string>>();
    const auto resources = j.at("resources").get<std::vector<std::string>>();
    inst.n_items = static_cast<int>(items.size());
    inst.n_resources = static_cast<int>(resources.size());
    const auto n = items.size();
    const auto r = resources.size();

    const auto sku_flags = read_vector<bool>(j, "is_sku", n);
    inst.is_sku.assign(sku_flags.begin(), sku_flags.end());
    inst.resource = read_vector<int>(j, "resource", n);
    inst.lead_time = read_vector<int>(j, "lead_time", n);
    inst.process_time = read_vector<double>(j, "process_time", n);
    inst.setup_time = read_vector<double>(j, "setup_time", n);
    inst.setup_cost = read_vector<double>(j, "setup_cost", n);
    inst.holding_cost = read_vector<double>(j, "holding_cost", n);
    inst.backlog_cost = read_vector<double>(j, "backlog_cost", n);
    inst.initial_inventory = read_vector<double>(j, "initial_inventory", n);
    inst.capacity = read_vector<double>(j, "capacity", r);
    inst.max_overtime = read_vector<double>(j, "max_overtime", r);
    inst.overtime_cost = read_vector<double>(j, "overtime_cost", r);

    inst.components.assign(n, {});
    inst.users.assign(n, {});
    for (const auto& edge : j.at("bom")) {
        const int parent = edge.at("parent").get<int>();
        const int child = edge.at("child").get<int>();
        const double qty = edge.at("qty").get<double>();
        if (parent < 0 || child < 0 || parent >= inst.n_items || child >= inst.n_items) {
            throw std::runtime_error("BOM edge refers to an unknown item");
        }
        inst.components[static_cast<std::size_t>(parent)].push_back({child, qty});
        inst.users[static_cast<std::size_t>(child)].push_back({parent, qty});
    }

    const auto rows = j.at("demand").get<std::vector<std::vector<double>>>();
    if (rows.size() != n) throw std::runtime_error("demand must have one row per item");
    inst.demand.reserve(n * static_cast<std::size_t>(inst.n_weeks));
    for (const auto& row : rows) {
        if (row.size() != static_cast<std::size_t>(inst.n_weeks)) {
            throw std::runtime_error("demand row has the wrong number of weeks");
        }
        inst.demand.insert(inst.demand.end(), row.begin(), row.end());
    }
    validate(inst);
    return inst;
}

Instance load_instance(const std::filesystem::path& path) {
    std::ifstream in(path);
    if (!in) throw std::runtime_error("cannot open instance file " + path.string());
    std::stringstream buffer;
    buffer << in.rdbuf();
    auto inst = parse_instance(buffer.str());
    if (inst.name.empty()) inst.name = path.stem().string();
    return inst;
}

void validate(const Instance& inst) {
    if (inst.n_items <= 0 || inst.n_weeks <= 0 || inst.n_resources <= 0) {
        throw std::runtime_error("instance needs at least one item, week and resource");
    }
    bool seen_recipe = false;
    for (int i = 0; i < inst.n_items; ++i) {
        const auto u = static_cast<std::size_t>(i);
        if (inst.is_sku[u] && seen_recipe) throw std::runtime_error("items must be stored SKUs first, then recipes");
        if (!inst.is_sku[u]) seen_recipe = true;
        if (inst.resource[u] < 0 || inst.resource[u] >= inst.n_resources) {
            throw std::runtime_error("item assigned to an unknown resource");
        }
        if (inst.lead_time[u] < 0 || inst.lead_time[u] >= inst.n_weeks) {
            throw std::runtime_error("lead time must be in [0, weeks)");
        }
        if (inst.process_time[u] < 0 || inst.setup_time[u] < 0 || inst.setup_cost[u] < 0 || inst.holding_cost[u] < 0 ||
            inst.backlog_cost[u] < 0 || inst.initial_inventory[u] < 0) {
            throw std::runtime_error("item data must be non-negative");
        }
        for (const auto& c : inst.components[u]) {
            const auto cu = static_cast<std::size_t>(c.item);
            if (!inst.is_sku[u] || inst.is_sku[cu] || !inst.components[cu].empty() || c.qty <= 0) {
                throw std::runtime_error("the engine handles two levels: SKUs draw from recipes with qty > 0");
            }
        }
        if (!inst.is_sku[u]) {
            for (int t = 0; t < inst.n_weeks; ++t) {
                if (inst.demand[inst.cell(i, t)] != 0.0)
                    throw std::runtime_error("recipes cannot have external demand");
            }
        }
    }
    for (double d : inst.demand) {
        if (d < 0) throw std::runtime_error("demand must be non-negative");
    }
}

}  // namespace lse
