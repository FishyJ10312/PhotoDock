import subprocess,unittest
from pathlib import Path

class JobCancelUITests(unittest.TestCase):
 def check(self,name):
  result=subprocess.run(['node',str(Path(__file__).with_name('job_cancel.cjs')),name],capture_output=True,text=True,timeout=10)
  self.assertEqual(result.returncode,0,result.stdout+result.stderr)
 def test_pending_deduplicates_and_poll_confirms_stop(self):self.check('pending')
 def test_unconfirmed_request_does_not_claim_task_stopped(self):self.check('unconfirmed')
 def test_malformed_reply_keeps_request_unconfirmed(self):self.check('malformed')
 def test_saving_boundary_reports_result_is_retained(self):self.check('saving')
 def test_late_ack_and_stale_poll_do_not_revert_confirmed_stop(self):self.check('late_ack')
 def test_lost_ack_can_be_resolved_by_observed_server_status(self):self.check('lost_ack_resolved_by_poll')
 def test_invalid_identifier_never_posts(self):self.check('invalid')
 def test_cleanup_warning_is_not_hidden_by_stop_confirmation(self):self.check('cleanup_warning')

if __name__=='__main__':unittest.main()
