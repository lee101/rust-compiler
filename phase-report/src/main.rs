use analyzeme::ProfilingData;
use std::{cmp::Reverse, env, error::Error, path::Path};

fn main() -> Result<(), Box<dyn Error + Send + Sync>> {
    let arg = env::args_os()
        .nth(1)
        .ok_or("expected a .mm_profdata file")?;
    let data = ProfilingData::new(Path::new(&arg))?;
    let mut stats = data.perform_analysis();
    stats.query_data.sort_by_key(|q| Reverse(q.self_time));
    for q in stats.query_data {
        println!(
            "{}\t{}\t{}",
            q.label,
            q.self_time.as_nanos(),
            q.invocation_count
        );
    }
    Ok(())
}
