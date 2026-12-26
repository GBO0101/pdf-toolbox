"""Launch the actual main() with an invisible Tk root, verify and close."""
import json
import tkinter as tk
import main

orig=tk.Tk
observed={}
def factory(*args,**kwargs):
    root=orig(*args,**kwargs);root.attributes("-alpha",0)
    def inspect():
        observed["title_ok"]="PDF" in root.title()
        pending=[root];texts=[]
        while pending:
            w=pending.pop();pending.extend(w.winfo_children())
            if "text" in w.keys():texts.append(str(w.cget("text")))
        observed["tool_labels"]={tool.key:tool.label in texts for tool in main.TOOLS}
        observed["hidden"]=float(root.attributes("-alpha"))==0
        root.tk.call(root.protocol("WM_DELETE_WINDOW"))
    root.after(850,inspect)
    return root
tk.Tk=factory
main.main()
assert observed.get("title_ok") and observed.get("hidden") and len(observed["tool_labels"])==7 and all(observed["tool_labels"].values()),observed
print(json.dumps({"case":"real_main_entry","pass":True,**observed},ensure_ascii=False))

