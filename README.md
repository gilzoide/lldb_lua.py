# lldb_lua.py
LLDB Python script that adds custom commands that help debugging Lua states.

> Note: currently all commands use the first `lua_State` found as function argument in the current thread's stack.


## Loading the script
To load the script, run the following command inside LLDB session:
```
command script import /path/to/lldb_lua.py
```

You can also add the command above to your `~/.lldbinit` to load it automatically in every session.

> Note for VSCode users: VSCode launch configuration with type `cppdbg` does not load `~/.lldbinit` automatically.
> Add the following to the launch configuration to ensure it gets loaded:
> ```json
> "setupCommands": [{"text": "command source ~/.lldbinit"}]
> ```


## Commands
- `lua backtrace` or `lua bt`: Prints the backtrace got using `luaL_getbacktrace`
- `lua stack`: Prints all values in the current Lua stack
- `lua expr [...]`: Evaluates Lua code and print returned values (REPL)
