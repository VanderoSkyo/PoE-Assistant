-- Which syntax extensions does a given LuaJIT build understand?
-- Each snippet is tried as a plain file and as a file whose first line is "#@" (the marker used by Path of Building's sources).
local tests = {
  { "compound +=",        "local a = 1 a += 1" },
  { "compound ..=",       'local a = "x" a ..= "y"' },
  { "continue",           "for i = 1, 2 do if i == 1 then continue end end" },
  { "safe navigation ?.", "local a = nil local b = a?.x" },
  { "null coalescing ??", "local a = nil local b = a ?? 1" },
  { "not equal !=",       "local x = 1 != 2" },
  { "logical && ||",      "local x = true && false || true" },
  { "const",              "const x = 1" },
  { "number underscore",  "local x = 1_000" },
}

local function try(code, header)
  local path = os.tmpname()
  local f = assert(io.open(path, "w"))
  f:write(header and "#@\n" or "", code, "\n")
  f:close()
  local fn = loadfile(path)
  os.remove(path)
  return fn ~= nil
end

print("LuaJIT: " .. (jit and jit.version or "?"))
print(string.format("%-22s %-8s %-8s", "feature", "plain", "with #@"))
for _, t in ipairs(tests) do
  print(string.format("%-22s %-8s %-8s", t[1], tostring(try(t[2], false)), tostring(try(t[2], true))))
end
