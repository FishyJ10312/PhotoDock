"""Fixed-identity native trajectories and measured closures, not matrix cycles."""
import time
import numpy as np
from photometric_observations import track_native, _distance, _inside
from shared_surfaces import _two_dimensional


def _content_at(labels,coords):
    xy=np.rint(np.where(np.isfinite(coords),coords,-100)).astype(int)
    good=(xy[:,0]>=0)&(xy[:,1]>=0)&(xy[:,0]<labels.shape[1])&(xy[:,1]<labels.shape[0])
    out=np.zeros(len(coords),labels.dtype);i=np.flatnonzero(good)
    out[i]=labels[xy[i,1],xy[i,0]]
    return out


def trace_native_path(path,points,query_ids,expected_roles,expected_components,nodes,labels,components,*,deadline):
    def budget():
        if time.monotonic()>deadline:raise TimeoutError('predeclared real path compute budget exhausted')
    n=len(points);valid=np.ones(n,bool);coords=np.asarray(points,np.float32).copy()
    positions=[coords.copy()];cycles=[];walk=np.zeros(n);step_flags=[]
    distances={i:_distance(nodes[i]['visible']) for i in path}
    def observed(i,p):
        return _inside(p,distances[i])&(_content_at(labels,p)==expected_roles)&(_content_at(components,p)==expected_components)
    for source,target in zip(path[:-1],path[1:]):
        budget();previous=coords.copy()
        coords,good,_=track_native(nodes[source]['gray'],nodes[target]['gray'],previous,previous.copy())
        back,reverse_good,_=track_native(nodes[target]['gray'],nodes[source]['gray'],coords,previous.copy())
        cycle=np.linalg.norm(back-previous,axis=1);step=np.linalg.norm(coords-previous,axis=1)
        flags=good&reverse_good&observed(source,previous)&observed(target,coords)&observed(source,back)&(step<=2)&(cycle<=.3)
        valid&=flags;walk+=step;positions.append(coords.copy());cycles.append(cycle);step_flags.append(flags)
    terminal=coords.copy();reverse=terminal.copy();reverse_flags=np.ones(n,bool)
    for source,target in zip(path[:0:-1],path[-2::-1]):
        budget();start=reverse.copy()
        # Independent native observation with frozen-canvas initialization;
        # never reuse an inverted fitted matrix or forward stored coordinates.
        reverse,good,_=track_native(nodes[source]['gray'],nodes[target]['gray'],start,start.copy())
        flags=good&observed(source,start)&observed(target,reverse)&(np.linalg.norm(reverse-start,axis=1)<=2)
        reverse_flags&=flags
    budget()
    closing,closing_good,_=track_native(nodes[path[-1]]['gray'],nodes[path[0]]['gray'],terminal,terminal.copy())
    valid&=reverse_flags&closing_good&observed(path[-1],terminal)&observed(path[0],closing)
    displacement=np.linalg.norm(terminal-points,axis=1)
    reverse_error=np.linalg.norm(reverse-points,axis=1);direct_error=np.linalg.norm(closing-points,axis=1)
    cycle_array=np.stack(cycles) if cycles else np.empty((0,n))
    rows=[]
    for role,component in sorted(set(zip(expected_roles.tolist(),expected_components.tolist()))):
        ids=np.flatnonzero((expected_roles==role)&(expected_components==component));good_ids=ids[valid[ids]]
        p=points[ids];discovery=((np.floor(p[:,0]/64)+np.floor(p[:,1]/64))%2)==0
        spatial=len(p[discovery])>=12 and len(p[~discovery])>=6 and _two_dimensional(p[discovery]) and _two_dimensional(p[~discovery])
        complete=len(ids)>0 and len(good_ids)==len(ids)
        def full(values):return float(values[ids].max()) if complete else None
        def diagnostic(values):return float(values[good_ids].max()) if len(good_ids) else None
        rows.append({'role_id':int(role),'component_id':int(component),'fixed_query_ids':query_ids[ids].tolist(),
                     'predeclared_visible_queries':len(ids),'measured_queries':len(good_ids),
                     'unresolved_query_ids':query_ids[ids[~valid[ids]]].tolist(),
                     'same_component_two_dimensional_discovery_and_holdout':bool(spatial),
                     'maximum_terminal_displacement_px':full(displacement),'maximum_walk_length_bound_px':full(walk),
                     'maximum_reverse_closure_px':full(reverse_error),'maximum_direct_native_closure_px':full(direct_error),
                     'maximum_measured_hop_cycle_px':float(cycle_array[:,ids].max()) if complete else None,
                     'sum_measured_hop_cycle_maxima_px':float(cycle_array[:,ids].max(axis=1).sum()) if complete else None,
                     'valid_subset_diagnostic_not_complete_qualification':{
                         'queries':len(good_ids),'maximum_terminal_px':diagnostic(displacement),'maximum_walk_bound_px':diagnostic(walk),
                         'maximum_reverse_closure_px':diagnostic(reverse_error),'maximum_direct_closure_px':diagnostic(direct_error),
                         'endpoint_pass_but_walk_bound_fail_queries':int(((displacement[good_ids]<=.5)&(walk[good_ids]>.5)).sum())},
                     'no_query_deleted_after_observation':True})
    arrays={'fixed_query_ids':query_ids,'fixed_points':points,'forward_positions':np.stack(positions),
            'hop_native_cycles':cycle_array,'hop_observed_flags':np.stack(step_flags),
            'independent_reverse_endpoints':reverse,'direct_native_closing_endpoints':closing,
            'all_observed_flags':valid,'walk_length_bound_px':walk,'terminal_displacement_px':displacement}
    return rows,arrays
