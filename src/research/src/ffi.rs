// C owns the config and the callback output. Rust owns the returned tool text.
use serde_json::Value;
use std::ffi::{CStr, CString, c_char, c_int, c_void};

type Generate =
    unsafe extern "C" fn(*const c_void, *const c_char, *const c_char, *mut c_int) -> *mut c_char;
type Release = unsafe extern "C" fn(*mut c_void);

#[unsafe(no_mangle)]
extern "C" fn hybrid_research_catalog() -> *mut c_char {
    CString::new(crate::catalog().to_string())
        .unwrap()
        .into_raw()
}

#[unsafe(no_mangle)]
unsafe extern "C" fn hybrid_research_free(text: *mut c_char) {
    unsafe {
        drop(CString::from_raw(text));
    }
}

#[unsafe(no_mangle)]
unsafe extern "C" fn hybrid_research_execute(
    params: *const c_char,
    cfg: *const c_void,
    generate: Generate,
    release: Release,
    status: *mut c_int,
) -> *mut c_char {
    let run = || {
        let request: Value = serde_json::from_slice(unsafe { CStr::from_ptr(params) }.to_bytes())
            .map_err(|e| (-32602, e.to_string()))?;
        crate::execute(&request, |system, prompt| {
            let system = CString::new(system).map_err(|e| e.to_string())?;
            let prompt = CString::new(prompt).map_err(|e| e.to_string())?;
            let mut failed = 0;
            let raw = unsafe { generate(cfg, system.as_ptr(), prompt.as_ptr(), &mut failed) };
            let output = unsafe { CStr::from_ptr(raw) }
                .to_string_lossy()
                .into_owned();
            unsafe { release(raw.cast()) };
            if failed == 0 { Ok(output) } else { Err(output) }
        })
    };
    let (code, text) = match std::panic::catch_unwind(run) {
        Ok(Ok(value)) => (0, value.to_string()),
        Ok(Err(error)) => error,
        Err(_) => (-32000, "Research operation failed".into()),
    };
    unsafe {
        *status = code;
    }
    CString::new(text.replace('\0', "�")).unwrap().into_raw()
}
