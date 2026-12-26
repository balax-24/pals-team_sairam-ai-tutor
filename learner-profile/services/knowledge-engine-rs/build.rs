fn main() -> Result<(), Box<dyn std::error::Error>> {
    println!("cargo:rerun-if-changed=../../contracts/proto/knowledge_engine.proto");
    tonic_build::configure()
        .build_server(true)
        .build_client(false)
        .compile_protos(&["../../contracts/proto/knowledge_engine.proto"], &["../../contracts/proto"])?;
    Ok(())
}
