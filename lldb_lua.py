"""
LLDB module for debugging Lua states.

Currently all commands use the first `lua_State` found as function argument in the current thread's stack.

Loading the module (for example inside ~/.lldbinit):
  command script import /path/to/lldb_lua.py

Commands:
  lua (backtrace | bt)       Prints Lua backtrace got from luaL_traceback
  lua stack                  Prints Lua stack values, from top to bottom
  lua expr [...]             Evaluates Lua code and print returned values (REPL)
"""

import json

# basic types
LUA_TNONE = -1
LUA_TNIL = 0
LUA_TBOOLEAN = 1
LUA_TLIGHTUSERDATA = 2
LUA_TNUMBER = 3
LUA_TSTRING = 4
LUA_TTABLE = 5
LUA_TFUNCTION = 6
LUA_TUSERDATA = 7
LUA_TTHREAD = 8

# thread status
LUA_OK = 0
LUA_YIELD = 1
LUA_ERRRUN = 2
LUA_ERRSYNTAX = 3
LUA_ERRMEM = 4
LUA_ERRERR = 5

ERROR_MESSAGES = {
    LUA_OK: "ok",
    LUA_YIELD: "yielded",
    LUA_ERRRUN: "runtime error",
    LUA_ERRSYNTAX: "syntax error",
    LUA_ERRMEM: "memory error",
    LUA_ERRERR: "error in error handler",
}


class ExpressionError(Exception):
    pass


class LuaState:
    def __init__(self, lua_state_val):
        self.lua_state_val = lua_state_val
        self.lua_state = f"(lua_State*){lua_state_val.value}"
        self.reset_top = []

    def gettop(self) -> int:
        return int(self._evaluate("lua_gettop").value)

    def settop(self, top: int):
        self._evaluate_void("lua_settop", top)

    def gettype(self, index: int) -> int:
        return int(self._evaluate("lua_type", index).value)

    def typename(self, lua_type: int) -> int:
        return self._evaluate("lua_typename", lua_type).summary.strip('"')

    def toboolean(self, index: int) -> bool:
        return bool(int(self._evaluate("lua_toboolean", index).value))

    def tonumber(self, index: int) -> float:
        return float(self._evaluate("lua_tonumberx", index, None).value)

    def tostring(self, index: int) -> str:
        return self._evaluate("lua_tolstring", index, None).summary

    def topointer(self, index: int) -> str:
        return self._evaluate("lua_topointer", index).value

    def absindex(self, index: int) -> int:
        try:
            return int(self._evaluate("lua_absindex", index).value)
        except:
            if index < 0 and index > -1000:
                index += self.gettop() + 1
            return index

    def pcall(self, num_args: int, num_ret: int) -> int:
        try:
            return int(self._evaluate("lua_pcallk", num_args, num_ret, 0, 0, None).value)
        except ExpressionError:
            return int(self._evaluate("lua_pcall", num_args, num_ret, 0).value)

    def describe(self, index: int) -> str:
        index = self.absindex(index)
        lua_type = self.gettype(index)
        if lua_type in [LUA_TNONE, LUA_TNIL]:
            return "nil"
        elif lua_type == LUA_TBOOLEAN:
            return "true" if self.toboolean(index) else "false"
        elif lua_type == LUA_TNUMBER:
            num = self.tonumber(index)
            if num.is_integer():
                return str(int(num))
            else:
                return str(num)
        elif lua_type == LUA_TSTRING:
            return self.tostring(index)
        else:
            type_name = self.typename(lua_type)
            ptr = self.topointer(index)
            stringified = f"{type_name}: {ptr}"
            # Call __tostring if there is any
            tostring_result = self._apply_tostring(index)
            if tostring_result:
                stringified += f", __tostring: {tostring_result}"
            return stringified

    def traceback(self, message: str = "", level: int = 0) -> str:
        with self:
            self._evaluate_void("luaL_traceback", self, message, level)
            return self.tostring(-1)

    def dostring(self, script: str):
        with self:
            # support for "= value" idiom from Lua 5.1 REPL
            script = script.lstrip('=')

            load_status = int(self._evaluate("luaL_loadstring", f"return {script}").value)
            if load_status != LUA_OK:
                load_status = int(self._evaluate("luaL_loadstring", script).value)

            if load_status == LUA_OK:
                previous_top = self.gettop() - 1
                call_status = self.pcall(0, -1)
                if call_status == LUA_OK:
                    if self.gettop() - previous_top == 1:
                        print(self.describe(-1))
                    else:
                        for i in range(previous_top + 1, self.gettop() + 1):
                            print(f"[{i - previous_top}] {self.describe(i)}")
                else:
                    error = self.tostring(-1)
                    print(f"Error: {error}")
            else:
                error = self.tostring(-1)
                print(f"Error: {error}")


    def __enter__(self):
        self.reset_top.append(self.gettop())

    def __exit__(self, exc_type, exc_value, traceback):
        if self.reset_top:
            self.settop(self.reset_top[-1])
            self.reset_top.pop()

    def _evaluate(self, capi, *args):
        c_args = self._args_to_c(self, *args)
        value = self.lua_state_val.frame.EvaluateExpression(f"{capi}({', '.join(c_args)})")
        if value.error and value.error.type > 0:
            raise ExpressionError(value.error.description)
        return value

    def _evaluate_void(self, capi, *args):
        c_args = self._args_to_c(self, *args)
        self.lua_state_val.frame.EvaluateExpression(f"{capi}({', '.join(c_args)})")

    def _args_to_c(self, *args):
        c_args = []
        for arg in args:
            if arg is None:
                c_args.append("NULL")
            elif arg is self:
                c_args.append(self.lua_state)
            else:
                # Using JSON instead of repr to make sure strings use double quotes
                c_args.append(json.dumps(arg))
        return c_args

    def _apply_tostring(self, index: int) -> str:
        with self:
            index = self.absindex(index)
            has_tostring = int(self._evaluate("luaL_getmetafield", index, "__tostring").value)
            if has_tostring:
                self._evaluate_void("lua_pushvalue", index)
                call_status = self.pcall(1, 1)
                result = self.tostring(-1)
                if call_status == LUA_OK:
                    return result
                else:
                    print(f"Error running __tostring: {result}")
        return ""


def _find_luastate(exe_ctx):
    for frame in exe_ctx.thread.frames:
        for var in frame.arguments:
            if var.type.name.lstrip().startswith("lua_State"):
                return var
    return None


def print_backtrace(debugger, command, exe_ctx, result, internal_dict):
    lua_state_val = _find_luastate(exe_ctx)
    if not lua_state_val:
        print("No lua_State found")
        return

    lua_state = LuaState(lua_state_val)
    with lua_state:
        traceback = lua_state.traceback()
        print(traceback)


def print_stack(debugger, command, exe_ctx, result, internal_dict):
    lua_state_val = _find_luastate(exe_ctx)
    if not lua_state_val:
        print("No lua_State found")
        return

    lua_state = LuaState(lua_state_val)
    with lua_state:
        for i in range(lua_state.gettop(), 0, -1):
            print(f"[{i}] {lua_state.describe(i)}")


def evaluate(debugger, command, exe_ctx, result, internal_dict):
    lua_state_val = _find_luastate(exe_ctx)
    if not lua_state_val:
        print("No lua_State found")
        return

    lua_state = LuaState(lua_state_val)
    lua_state.dostring(command)


def __lldb_init_module(debugger, internal_dict):
    debugger.HandleCommand('command container add -h "Commands for debugging the currently running lua_State" lua')
    debugger.HandleCommand('command script add -f lldb_lua.print_backtrace -h "Print backtrace of Lua" lua backtrace')
    debugger.HandleCommand('command script add -f lldb_lua.print_backtrace -h "Print backtrace of Lua" lua bt')
    debugger.HandleCommand('command script add -f lldb_lua.print_stack -h "Print values in the Lua stack" lua stack')
    debugger.HandleCommand('command script add -f lldb_lua.evaluate -h "Evaluate Lua expression and print its result" lua expr')
