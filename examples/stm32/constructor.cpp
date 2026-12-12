namespace {
volatile unsigned value;
struct Startup {
    Startup() {
        value = 41;
    }
};
Startup instance;
}  // namespace

extern "C" unsigned constructor_value() {
    return value;
}
