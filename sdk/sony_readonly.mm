// PhotoDock-owned SDK bridge. No camera write, delete, shutter or setting APIs.
// Credentials arrive on stdin and are never included in messages or argv.
#import <Foundation/Foundation.h>
#include "CameraRemote_SDK.h"
#include "IDeviceCallback.h"
#include <arpa/inet.h>
#include <algorithm>
#include <cctype>
#include <chrono>
#include <condition_variable>
#include <cstring>
#include <filesystem>
#include <iomanip>
#include <iostream>
#include <mutex>
#include <sstream>
#include <stdexcept>
#include <sys/resource.h>
#include <string>
#include <thread>
#include <vector>

namespace S = SCRSDK;
using Clock = std::chrono::steady_clock;

struct Failure : std::runtime_error {
    std::string code;
    NSDictionary *details;
    Failure(std::string c, std::string text, NSDictionary *d = @{})
      : std::runtime_error(text), code(std::move(c)), details(d) {}
};

static NSString *ns(const std::string &s) {
    NSString *v = [[NSString alloc] initWithBytes:s.data() length:s.size() encoding:NSUTF8StringEncoding];
    return v ?: @"";
}
static std::string str(id obj) {
    return [obj isKindOfClass:[NSString class]] ? std::string([(NSString *)obj UTF8String]) : "";
}
static std::string text(const char *v) { return v ? std::string(v) : ""; }
static std::string errorCode(S::CrError error) {
    switch(error) {
        case S::CrError_Connect_SSH_UserAuthenticationFailed:
        case S::CrError_Connect_SSH_ServerAuthenticationFailed: return "authentication_failed";
        case S::CrError_Connect_SSH_InvalidParameter: return "invalid_authentication";
        case S::CrError_Connect_SSH_ServerConnectFailed:
        case S::CrError_Connect_SSH_GetFingerprintFailed:
        case S::CrError_Connect_Connect:
        case S::CrError_Connect_ConnectIP:
        case S::CrError_Connect_Disconnected: return "connection_failed";
        case S::CrError_Connect_TimeOut: return "timeout";
        case S::CrError_Connect_FailBusy:
        case S::CrError_Contents_RejectRequest:
        case S::CrError_RemoteTransfer_GetContentsInfoListProcessing: return "camera_busy";
        case S::CrError_Connect_FailRejected: return "connection_rejected";
        case S::CrError_Connect_ContentsTransfer_NotSupported:
        case S::CrError_Connect_RemoteTransfer_NotSupported:
        case S::CrError_Connect_SSH_NotSupported: return "model_not_supported";
        case S::CrError_RemoteTransfer_ContentNotFound:
        case S::CrError_Contents_InvalidHandle: return "source_changed";
        case S::CrError_Contents_Transfer_Unsuccess: return "download_failed";
        default: return "sdk_error"; // Unknown errors need attention, not blind password retries.
    }
}
static void check(S::CrError error, const char *operation) {
    if (error != S::CrError_None) {
        std::ostringstream n; n << "0x" << std::hex << static_cast<unsigned>(error);
        throw Failure(errorCode(error), std::string(operation) + " failed", @{@"sdk_code":ns(n.str())});
    }
}
static std::string hex(const unsigned char *ptr, size_t size) {
    std::ostringstream out;
    for (size_t i=0; i<size; ++i) out << std::hex << std::setfill('0') << std::setw(2) << (unsigned)ptr[i];
    return out.str();
}
static std::string identifier(const S::ICrCameraObjectInfo *camera) {
    const auto ip = text(camera->GetIPAddressChar());
    if (!ip.empty() && ip != "0.0.0.0") return "wifi:" + ip;
    auto guid = text(camera->GetGuid());
    if (!guid.empty()) return "usb:" + guid;
    return "usb:" + hex(camera->GetId(), camera->GetIdSize());
}
static std::string fingerprint(S::ICrCameraObjectInfo *camera) {
    char buffer[4096]{}; CrInt32u length=sizeof(buffer);
    check(S::GetFingerprint(camera, buffer, &length), "fingerprint");
    if (length > sizeof(buffer)) throw Failure("protocol_error", "Invalid fingerprint length");
    return std::string(buffer, strnlen(buffer, length));
}
static std::string normalizedFingerprint(std::string value) {
    value.erase(std::remove_if(value.begin(), value.end(), [](unsigned char c){return std::isspace(c);}), value.end());
    if (value.rfind("SHA256:", 0)==0) value=value.substr(7);
    while (!value.empty() && value.back()=='=') value.pop_back();
    return value;
}

struct SDK {
    SDK() { if (!S::Init(0)) throw Failure("sdk_init_failed", "Sony SDK could not initialize"); }
    ~SDK() { S::Release(); }
};
struct Cameras {
    S::ICrEnumCameraObjectInfo *list=nullptr;
    Cameras() { check(S::EnumCameraObjects(&list), "discovery"); }
    ~Cameras() { if(list) list->Release(); }
};
struct Camera {
    S::ICrCameraObjectInfo *ptr=nullptr;
    ~Camera() { if(ptr) ptr->Release(); }
    Camera(const Camera &)=delete;
    Camera()=default;
};
static void selectCamera(Camera &out, const std::string &id) {
    if(id.rfind("wifi:",0)==0) {
        const auto ip=id.substr(5); in_addr address{};
        if(inet_pton(AF_INET, ip.c_str(), &address)!=1)
            throw Failure("invalid_address", "Enter an IPv4 address for the camera");
        CrInt8u mac[6]={0x02,0,0,0,0,1};
        check(S::CreateCameraObjectInfoEthernetConnection(&out.ptr, S::CrCameraDeviceModel_ILCE_7M5,
                  address.s_addr, mac, S::CrSSHsupport_ON), "camera address");
    } else {
        Cameras found;
        if(found.list) for(unsigned i=0;i<found.list->GetCount();++i) {
            const auto *p=found.list->GetCameraObjectInfo(i);
            if(identifier(p)!=id) continue;
            out.ptr=S::CreateCameraObjectInfo(p->GetName(),p->GetModel(),p->GetUsbPid(),p->GetIdType(),
                  p->GetIdSize(),p->GetId(),p->GetConnectionTypeName(),p->GetAdaptorName(),nullptr,p->GetSSHsupport());
            break;
        }
    }
    if(!out.ptr) throw Failure("device_not_found", "Camera is unavailable; connect it and try again");
    if(text(out.ptr->GetModel())!="ILCE-7M5")
        throw Failure("model_not_supported", "Read-only verification currently supports A7M5 only");
}

struct Callbacks : S::IDeviceCallback {
    std::mutex mutex; std::condition_variable changed;
    bool connected=false, disconnected=false, finished=false;
    unsigned error=0, notify=0; std::string filename;
    unsigned readySlots=0;
    void OnConnected(S::DeviceConnectionVersioin) override {
        std::lock_guard<std::mutex> l(mutex); connected=true; changed.notify_all();
    }
    void OnDisconnected(CrInt32u err) override {
        std::lock_guard<std::mutex> l(mutex); disconnected=true; if(err) error=err; changed.notify_all();
    }
    void OnError(CrInt32u err) override {
        std::lock_guard<std::mutex> l(mutex); error=err; changed.notify_all();
    }
    void OnNotifyRemoteTransferContentsListChanged(CrInt32u n,CrInt32u slot,CrInt32u) override {
        std::lock_guard<std::mutex> l(mutex);
        if(n==S::CrNotify_RemoteTransfer_Changed_All && slot>=1 && slot<=2) readySlots|=1u<<slot;
        changed.notify_all();
    }
    void OnNotifyRemoteTransferResult(CrInt32u n,CrInt32u,CrChar *path) override {
        std::lock_guard<std::mutex> l(mutex);
        if(n!=S::CrNotify_RemoteTransfer_InProgress) {notify=n;finished=true;filename=text(path);}
        changed.notify_all();
    }
    template<class F> void wait(F predicate, int seconds, const char *operation) {
        std::unique_lock<std::mutex> l(mutex);
        if(!changed.wait_for(l,std::chrono::seconds(seconds),[&]{return predicate()||error||disconnected;}))
            throw Failure("timeout",std::string(operation)+" timed out");
        if(error) check(static_cast<S::CrError>(error),operation);
        if(disconnected&&!predicate()) throw Failure("connection_failed","Camera connection was interrupted");
    }
};
struct Session {
    Callbacks cb; S::CrDeviceHandle handle=0;
    Session(Camera &camera, NSDictionary *auth, const std::string &deviceId) {
        const auto user=str(auth[@"username"]), password=str(auth[@"password"]);
        const auto trusted=str(auth[@"fingerprint"]);
        std::string current;
        if(camera.ptr->GetSSHsupport()==S::CrSSHsupport_ON) {
            current=fingerprint(camera.ptr);
            if(trusted.empty()) throw Failure("fingerprint_required","Compare this fingerprint with the camera before connecting",
                    @{@"fingerprint":ns(current),@"device_id":ns(deviceId)});
            if(normalizedFingerprint(current)!=normalizedFingerprint(trusted))
                throw Failure("fingerprint_mismatch","Camera fingerprint does not match the confirmed fingerprint");
            if(user.empty()||password.empty()) throw Failure("authentication_required","Enter the camera remote-access username and password");
        }
        try {
            const auto err=S::Connect(camera.ptr,&cb,&handle,S::CrSdkControlMode_RemoteTransfer,S::CrReconnecting_OFF,
                    user.empty()?nullptr:user.c_str(),password.empty()?nullptr:password.c_str(),
                    current.empty()?nullptr:current.c_str(),current.size());
            check(err,"connection");
            // Keep credentials alive until the asynchronous connection is completed.
            cb.wait([&]{return cb.connected;},40,"connection");
        } catch(...) { close();throw; }
    }
    void close() {
        if(!handle) return;
        S::Disconnect(handle);
        {std::unique_lock<std::mutex> l(cb.mutex);cb.changed.wait_for(l,std::chrono::seconds(5),[&]{return cb.disconnected;});}
        S::ReleaseDevice(handle);
        handle=0;
    }
    ~Session() { close(); }
    Session(const Session &)=delete;
};

static std::string date(const S::CrCaptureDate &v, bool utc=false) {
    if(v.year<1900 || v.year>2200 || v.month<1 || v.month>12 || v.day<1 || v.day>31 || v.hour>23 || v.minute>59 || v.sec>59)
        return "";
    char out[40];snprintf(out,sizeof(out),"%04u-%02u-%02uT%02u:%02u:%02u.%03u%s",v.year,v.month,v.day,v.hour,v.minute,v.sec,v.msec,utc?"Z":"");
    return out;
}
static unsigned long long property(Session &session, CrInt32u code, bool &present) {
    S::CrDeviceProperty *p=nullptr; CrInt32 count=0;
    const auto err=S::GetSelectDeviceProperties(session.handle,1,&code,&p,&count);
    if(err!=S::CrError_None) {if(p) S::ReleaseDeviceProperties(session.handle,p);check(err,"media status");}
    present=count>0 && p;
    const auto value=present?p[0].GetCurrentValue():0;
    if(p) S::ReleaseDeviceProperties(session.handle,p);
    return value;
}
static bool waitSlot(Session &session,unsigned slot) {
    auto until=Clock::now()+std::chrono::seconds(60);
    while(Clock::now()<until) {
        bool callbackReady=false;
        {std::lock_guard<std::mutex> l(session.cb.mutex);
            if(session.cb.error) check(static_cast<S::CrError>(session.cb.error),"media readiness");
            if(session.cb.disconnected) throw Failure("connection_failed","Camera connection was interrupted");
            callbackReady=(session.cb.readySlots&(1u<<slot))!=0;
        }
        bool known=false;
        auto status=property(session,slot==1?S::CrDeviceProperty_MediaSLOT1_Status:S::CrDeviceProperty_MediaSLOT2_Status,known);
        if(known&&status==S::CrSlotStatus_NoCard) return false;
        if(known&&status!=S::CrSlotStatus_OK&&status!=S::CrSlotStatus_CardRecognizing)
            throw Failure("media_error","Camera reports an unavailable memory card",@{@"slot":@(slot),@"status":@(status)});
        if(callbackReady) return true;
        const auto enabled=property(session,slot==1?S::CrDeviceProperty_MediaSLOT1_ContentsInfoListEnableStatus:S::CrDeviceProperty_MediaSLOT2_ContentsInfoListEnableStatus,known);
        if(known&&enabled==S::CrContentsInfoListEnableStatus_Enable) return true;
        std::this_thread::sleep_for(std::chrono::milliseconds(250));
    }
    throw Failure("camera_busy","Camera memory-card list is not ready",@{@"slot":@(slot)});
}

struct FileEntry {
    unsigned slot,contentId,fileId;
    unsigned long long size;
    std::string path,captured,capturedUTC,modified,modifiedUTC;
    int rating; bool protectedImage;
};
static std::vector<FileEntry> enumerate(Session &session) {
    std::vector<FileEntry> entries;
    for(unsigned slot=1;slot<=2;++slot) {
        if(!waitSlot(session,slot)) continue;
        const auto slotId=static_cast<S::CrSlotNumber>(slot);
        S::CrCaptureDate *dates=nullptr; CrInt32u dateCount=0;
        auto err=S::GetRemoteTransferCapturedDateList(session.handle,slotId,&dates,&dateCount);
        if(dates) S::ReleaseRemoteTransferCapturedDateList(session.handle,dates);
        check(err,"capture dates");
        if(!dateCount) continue;
        S::CrContentsInfo *contents=nullptr;CrInt32u count=0;S::CrCaptureDate base;
        err=S::GetRemoteTransferContentsInfoList(session.handle,slotId,S::CrGetContentsInfoListType_All,&base,0,&contents,&count);
        if(err!=S::CrError_None) {
            if(contents) S::ReleaseRemoteTransferContentsInfoList(session.handle,contents);
            check(err,"card contents");
        }
        try {
            if(count>100000 || (count&&!contents)) throw Failure("protocol_error","Invalid content list");
            for(unsigned i=0;i<count;++i) {
                const auto &c=contents[i];
                if(c.dummyContent) continue;
                if(c.filesNum>10000 || (c.filesNum&&!c.files)) throw Failure("protocol_error","Invalid file list");
                for(unsigned j=0;j<c.filesNum;++j) {
                    const auto &f=c.files[j];
                    if(!f.filePath||f.filePathLength==0||f.filePathLength>32768)
                        throw Failure("protocol_error","Invalid camera file path");
                    entries.push_back({slot,c.contentId,f.fileId,f.fileSize,
                        std::string(f.filePath,strnlen(f.filePath,f.filePathLength)),date(c.creationDatetimeLocaltime),
                        date(c.creationDatetimeUTC,true),date(c.modificationDatetimeLocaltime),
                        date(c.modificationDatetimeUTC,true),static_cast<int>(c.rating),c.protectionStatus});
                }
            }
        } catch(...) { if(contents) S::ReleaseRemoteTransferContentsInfoList(session.handle,contents);throw; }
        if(contents) S::ReleaseRemoteTransferContentsInfoList(session.handle,contents);
    }
    return entries;
}
static std::string baseName(std::string path) {
    std::replace(path.begin(),path.end(),'\\','/');
    auto position=path.find_last_of('/');return position==std::string::npos?path:path.substr(position+1);
}
static NSString *kind(const FileEntry &f) {
    const auto extension=[[ns(baseName(f.path)) pathExtension] lowercaseString];
    if([@[@"jpg",@"jpeg",@"heif",@"heic",@"arw",@"hif"] containsObject:extension]) return @"photo";
    if([@[@"mp4",@"mov",@"mxf"] containsObject:extension]) return @"video";
    return @"sidecar";
}
static NSDictionary *describe(const FileEntry &f,const std::string &deviceId) {
    // Session handles and content IDs intentionally stay out of persisted locators.
    NSDictionary *locator=@{@"device_id":ns(deviceId),@"slot":@(f.slot),@"path":ns(f.path),@"bytes":@(f.size),
                            @"captured":ns(f.captured),@"captured_utc":ns(f.capturedUTC),@"modified":ns(f.modified),@"modified_utc":ns(f.modifiedUTC)};
    std::string identity=deviceId+"|"+std::to_string(f.slot)+"|"+f.path+"|"+std::to_string(f.size)+"|"+f.captured+"|"+f.capturedUTC+"|"+f.modified+"|"+f.modifiedUTC;
    return @{@"device_id":ns(deviceId),@"source_key":ns(identity),@"name":ns(baseName(f.path)),@"bytes":@(f.size),
             @"captured":f.captured.empty()?(id)[NSNull null]:ns(f.captured),@"captured_utc":ns(f.capturedUTC),
             @"modified":ns(f.modified),@"modified_utc":ns(f.modifiedUTC),
             @"date_source":f.captured.empty()?@"unknown":@"sony_sdk_creation_local",
             @"kind":kind(f),@"rating":f.rating>=0&&f.rating<=5?(id)@(f.rating):(id)[NSNull null],
             @"protected":@(f.protectedImage),@"slot":@(f.slot),@"locator":locator};
}

static id dispatch(NSDictionary *request) {
    const auto action=str(request[@"action"]);
    if(action=="health") return @{@"sdk_version":@(S::GetSDKVersion()),@"protocol":@1,@"device_access":@NO};
    if(action!="discover" && action!="scan" && action!="download") throw Failure("invalid_action","Unsupported read-only operation");
    SDK sdk;
    if(action=="discover") {
        Cameras found;NSMutableArray *output=[NSMutableArray array];
        if(found.list) for(unsigned i=0;i<found.list->GetCount();++i) {
            const auto *p=found.list->GetCameraObjectInfo(i);
            auto model=text(p->GetModel());if(model!="ILCE-7M5") continue;
            std::string address=text(p->GetIPAddressChar());
            [output addObject:@{@"id":ns(identifier(p)),@"device_id":ns(identifier(p)),@"name":ns(text(p->GetName())),
                @"model":ns(model),@"serial":[NSNull null],@"transport":ns(text(p->GetConnectionTypeName())),
                @"address":ns(address),@"ssh_required":@(p->GetSSHsupport()==S::CrSSHsupport_ON),@"hardware_verified":@NO}];
        }
        return output;
    }
    const auto deviceId=str(request[@"device_id"]);
    if(deviceId.empty()) throw Failure("invalid_device","Choose a camera or enter its IP address");
    NSDictionary *auth=[request[@"auth"] isKindOfClass:[NSDictionary class]]?request[@"auth"]:@{};
    Camera camera;selectCamera(camera,deviceId);Session session(camera,auth,deviceId);
    auto entries=enumerate(session);
    if(action=="scan") {
        NSMutableArray *output=[NSMutableArray array];
        for(const auto &f:entries) [output addObject:describe(f,deviceId)];
        return output;
    }
    NSDictionary *wanted=request[@"locator"];
    if(![wanted isKindOfClass:[NSDictionary class]]) throw Failure("invalid_locator","Missing camera-file identity");
    const FileEntry *selected=nullptr;
    for(const auto &f:entries) {
        if(f.slot==[wanted[@"slot"] unsignedIntValue] && f.path==str(wanted[@"path"]) && f.size==[wanted[@"bytes"] unsignedLongLongValue]
                && f.captured==str(wanted[@"captured"]) && f.capturedUTC==str(wanted[@"captured_utc"])
                && f.modified==str(wanted[@"modified"]) && f.modifiedUTC==str(wanted[@"modified_utc"])) {
            if(selected) throw Failure("ambiguous_source","Camera-file identity is ambiguous");
            selected=&f;
        }
    }
    if(!selected) throw Failure("source_changed","Camera file changed or disappeared; scan again");
    const auto destination=str(request[@"destination"]);
    std::filesystem::path dst(destination);
    if(!dst.is_absolute() || std::filesystem::exists(dst) || !std::filesystem::is_directory(dst.parent_path()))
        throw Failure("invalid_destination","Download needs a new file inside an existing staging folder");
    auto parent=dst.parent_path().string(), name=dst.filename().string();
    check(S::GetRemoteTransferContentsDataFile(session.handle,static_cast<S::CrSlotNumber>(selected->slot),
             selected->contentId,selected->fileId,50*1024*1024,parent.data(),name.data()),"download");
    session.cb.wait([&]{return session.cb.finished;},1800,"download");
    if(session.cb.notify!=S::CrNotify_RemoteTransfer_Result_OK) throw Failure("download_failed","Camera did not complete this file transfer",
                   @{@"sdk_code":@(session.cb.notify)});
    if(!session.cb.filename.empty() && std::filesystem::weakly_canonical(session.cb.filename)!=std::filesystem::weakly_canonical(dst))
        throw Failure("unexpected_output","SDK returned a different destination file");
    if(!std::filesystem::is_regular_file(dst)||std::filesystem::file_size(dst)!=selected->size)
        throw Failure("size_mismatch","Received file size does not match the camera inventory");
    return @{@"bytes":@(selected->size),@"path":ns(dst.string()),@"complete":@YES};
}

int main() {
    rlimit noCore{0,0};setrlimit(RLIMIT_CORE,&noCore);
    @autoreleasepool {
        NSDictionary *response=nil;
        try {
            std::string input; std::getline(std::cin,input);
            if(input.size()>1024*1024) throw Failure("invalid_request","Request is too large");
            NSData *data=[NSData dataWithBytes:input.data() length:input.size()];
            id request=[NSJSONSerialization JSONObjectWithData:data options:0 error:nil];
            if(![request isKindOfClass:[NSDictionary class]]) throw Failure("invalid_request","Invalid JSON request");
            id result=dispatch(request);
            response=@{@"ok":@YES,@"result":result};
        } catch(const Failure &e) {
            response=@{@"ok":@NO,@"error":@{@"code":ns(e.code),@"message":ns(e.what()),@"details":e.details}};
        } catch(const std::exception &) {
            response=@{@"ok":@NO,@"error":@{@"code":@"native_error",@"message":@"Read-only SDK operation failed",@"details":@{}}};
        }
        NSData *output=[NSJSONSerialization dataWithJSONObject:response options:0 error:nil];
        std::cout.write((const char *)[output bytes],[output length]);std::cout << std::endl;
        return [response[@"ok"] boolValue]?0:1;
    }
}
