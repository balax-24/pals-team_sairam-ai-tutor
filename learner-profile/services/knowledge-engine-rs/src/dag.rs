use crate::types::{DagSpec, DagValidationOut};
use petgraph::algo::{is_cyclic_directed, toposort};
use petgraph::graph::{DiGraph, NodeIndex};
use std::collections::{HashMap, HashSet};
use std::time::Instant;

/// Builds a directed graph and validates strict acyclicity and structural consistency.
pub fn validate_dag(dag: &DagSpec) -> DagValidationOut {
    let start = Instant::now();
    let mut graph = DiGraph::<String, f64>::new();
    let mut index_map: HashMap<String, NodeIndex> = HashMap::new();

    for c in &dag.concepts {
        let idx = graph.add_node(c.concept_id.clone());
        index_map.insert(c.concept_id.clone(), idx);
    }

    let mut connected: HashSet<String> = HashSet::new();
    let mut missing_cycle_hint: Vec<String> = Vec::new();

    for e in &dag.edges {
        if e.from_concept_id == e.to_concept_id {
            missing_cycle_hint.push(e.from_concept_id.clone());
        }
        if let (Some(&u), Some(&v)) = (index_map.get(&e.from_concept_id), index_map.get(&e.to_concept_id)) {
            graph.add_edge(u, v, e.weight);
            connected.insert(e.from_concept_id.clone());
            connected.insert(e.to_concept_id.clone());
        }
    }

    let orphan_nodes: Vec<String> = if dag.concepts.len() > 1 {
        dag.concepts
            .iter()
            .filter(|c| !connected.contains(&c.concept_id))
            .map(|c| c.concept_id.clone())
            .collect()
    } else {
        Vec::new()
    };

    if is_cyclic_directed(&graph) || !missing_cycle_hint.is_empty() {
        let cycle_nodes = if !missing_cycle_hint.is_empty() {
            missing_cycle_hint
        } else {
            find_cycle_nodes(&graph)
        };
        return DagValidationOut {
            is_valid: false,
            topological_order: Vec::new(),
            cycle_nodes,
            orphan_nodes,
            duration_us: start.elapsed().as_micros() as u64,
        };
    }

    let topo = match toposort(&graph, None) {
        Ok(order) => order.into_iter().map(|idx| graph[idx].clone()).collect(),
        Err(_) => Vec::new(),
    };

    DagValidationOut {
        is_valid: true,
        topological_order: topo,
        cycle_nodes: Vec::new(),
        orphan_nodes,
        duration_us: start.elapsed().as_micros() as u64,
    }
}

fn find_cycle_nodes(graph: &DiGraph<String, f64>) -> Vec<String> {
    let mut state: HashMap<NodeIndex, u8> = HashMap::new(); // 0=unvisited, 1=visiting, 2=done
    let mut stack: Vec<NodeIndex> = Vec::new();

    fn dfs(
        u: NodeIndex,
        graph: &DiGraph<String, f64>,
        state: &mut HashMap<NodeIndex, u8>,
        stack: &mut Vec<NodeIndex>,
    ) -> Option<Vec<String>> {
        state.insert(u, 1);
        stack.push(u);
        for v in graph.neighbors(u) {
            match state.get(&v).copied().unwrap_or(0) {
                0 => {
                    if let Some(cycle) = dfs(v, graph, state, stack) {
                        return Some(cycle);
                    }
                }
                1 => {
                    if let Some(pos) = stack.iter().position(|&x| x == v) {
                        let mut cycle: Vec<String> = stack[pos..].iter().map(|&idx| graph[idx].clone()).collect();
                        cycle.push(graph[v].clone());
                        return Some(cycle);
                    }
                }
                _ => {}
            }
        }
        stack.pop();
        state.insert(u, 2);
        None
    }

    for node in graph.node_indices() {
        if state.get(&node).copied().unwrap_or(0) == 0 {
            if let Some(cycle) = dfs(node, graph, &mut state, &mut stack) {
                return cycle;
            }
        }
    }
    Vec::new()
}
