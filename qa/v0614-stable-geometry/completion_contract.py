"""Distinguish complete full-scene transport from source-only diagnostics."""
def validate_complete_transport(record, scene, fingerprint):
    required = {'pixels.npy', 'eligible.npy', 'required.npy'}
    files = record.get('payload_files')
    if (record.get('scene') != scene or record.get('only_source') is not None or
            record.get('input_contract_before_after_equal') is not True or
            record.get('input_contract_fingerprint') != fingerprint or
            not isinstance(files, dict) or set(files) != required):
        raise ValueError('incomplete or wrong-kind transport completion')
    return files
